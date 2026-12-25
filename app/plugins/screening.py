"""Screen what enters and leaves the model.

Layers, in order of trust:
1. Deterministic: base64 pre-decode, injection regex on tool output, card mask.
2. Model Armor (optional): prompt-injection and jailbreak classifier on user
   prompts and on tool output. Enabled when MODEL_ARMOR_TEMPLATE is set.

Model Armor errors are logged and skipped. The deterministic layer and the
tool scope layer still hold, and a Model Armor outage must not refuse every
request.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.code_executors.code_execution_utils import CodeExecutionUtils
from google.adk.models import LlmRequest, LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from .cards import StreamMasker, mask_cards
from .code_check import why_blocked
from .guards import (
    WITHHELD,
    looks_like_prompt_attack,
    map_strings,
    note_truncation,
    with_decoded_base64,
    withhold_injected,
)

# ADK's default code fence is ```tool_code. Gemini reads that in chat history
# as its own tool-call syntax and fails the next turn with
# MALFORMED_FUNCTION_CALL, so code goes in plain python fences.
PYTHON_FENCE = [("```python\n", "\n```")]

logger = logging.getLogger(__name__)

REFUSAL = "I can't help with that request."
CODE_BLOCKED = "I can't run that code. It needs something the code tool doesn't allow."
SCREENED_TOOLS = frozenset({"get_support_notes"})


def _armor_client_and_template():
    """Build a Model Armor client, or return None when it is not configured.

    UNTESTED against a live project. Agent Identity tokens are certificate
    bound, so use the mTLS host when a client cert is available. If the call
    fails with HTTP 401, check this endpoint first.
    """
    template = os.environ.get("MODEL_ARMOR_TEMPLATE")  # template id only
    if not template:
        return None
    from google.api_core.client_options import ClientOptions
    from google.auth.transport import mtls
    from google.cloud import modelarmor_v1

    project = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
    use_mtls = mtls.should_use_client_cert() and mtls.has_default_client_cert_source()
    host = f"modelarmor.{location}.rep.{'mtls.' if use_mtls else ''}googleapis.com"
    client = modelarmor_v1.ModelArmorClient(
        transport="rest", client_options=ClientOptions(api_endpoint=host)
    )
    name = f"projects/{project}/locations/{location}/templates/{template}"
    return client, name, modelarmor_v1


def armor_flags(text: str) -> bool:
    """True when Model Armor reports a match on `text`. False when unconfigured."""
    try:
        built = _armor_client_and_template()
        if built is None:
            return False
        client, name, ma = built
        resp = client.sanitize_user_prompt(
            request=ma.SanitizeUserPromptRequest(
                name=name, user_prompt_data=ma.DataItem(text=text)
            )
        )
        return (
            resp.sanitization_result.filter_match_state
            == ma.FilterMatchState.MATCH_FOUND
        )
    except Exception:
        logger.exception("Model Armor call failed; relying on deterministic layers")
        return False


def _last_user_text(llm_request: LlmRequest) -> str:
    for content in reversed(llm_request.contents or []):
        if content.role == "user":
            return "\n".join(p.text for p in content.parts or [] if p.text)
    return ""


def _code_to_run(content: types.Content) -> str | None:
    """Return the code ADK would run, found by ADK's own parser.

    A parser of our own could disagree with ADK's about where a block ends, and
    code hidden in the difference would run unchecked.
    """
    return CodeExecutionUtils.extract_code_and_truncate_content(
        content.model_copy(deep=True), PYTHON_FENCE
    )


def _refusal() -> LlmResponse:
    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(text=REFUSAL)])
    )


class ScreeningPlugin(BasePlugin):
    def __init__(self) -> None:
        super().__init__(name="screening")
        self._streams: dict[str, StreamMasker] = {}

    async def before_model_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest
    ) -> LlmResponse | None:
        text = _last_user_text(llm_request)
        if not text:
            return None
        decoded = with_decoded_base64(text)  # Model Armor does not decode
        if looks_like_prompt_attack(decoded) or armor_flags(decoded):
            return _refusal()  # returning an LlmResponse skips the LLM call
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict,
    ) -> dict | None:
        def _screen(text: str) -> str:
            text = mask_cards(text)
            if tool.name in SCREENED_TOOLS:
                text = withhold_injected(text)
                if text != WITHHELD and armor_flags(text):
                    text = WITHHELD
            return text

        screened = map_strings(result, _screen)
        return note_truncation(tool.name, tool_args, screened)

    async def after_model_callback(
        self, *, callback_context: CallbackContext, llm_response: LlmResponse
    ) -> LlmResponse | None:
        # Chunks of one streamed reply share a masker. The complete reply, which
        # ADK sends after the chunks and stores, is masked as a whole.
        key = callback_context.invocation_id
        if llm_response.partial:
            mask = self._streams.setdefault(key, StreamMasker()).feed
        else:
            self._streams.pop(key, None)
            mask = mask_cards
        if not llm_response.content or not llm_response.content.parts:
            return None
        # Chunks are only shown. ADK runs code from the complete reply.
        if not llm_response.partial:
            code = _code_to_run(llm_response.content)
            if code is not None and (reason := why_blocked(code)):
                logger.warning("Blocked generated code: %s", reason)
                llm_response.content = types.Content(
                    role="model", parts=[types.Part(text=CODE_BLOCKED)]
                )
                return llm_response
        for part in llm_response.content.parts:
            if part.text:
                part.text = mask(part.text)
        return llm_response

    async def after_run_callback(self, *, invocation_context) -> None:
        # A cancelled stream has no complete reply to clear its masker.
        self._streams.pop(invocation_context.invocation_id, None)
