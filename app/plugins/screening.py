"""Screen what enters and leaves the model.

1. Offline checks: injection wording, hidden text, card numbers, generated code.
2. Model Armor, when MODEL_ARMOR_TEMPLATE is set: a classifier for prompts and
   for tool results that hold other people's text.

When Model Armor cannot be reached, MODEL_ARMOR_ON_FAILURE decides: `allow` (the
default) logs the error and relies on the other controls, `block` refuses.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.code_executors.code_execution_utils import CodeExecutionUtils
from google.adk.integrations.model_armor import ModelArmorConfig, ModelArmorPlugin
from google.adk.models import LlmRequest, LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from app.audit import AuditLog
from app.auth.settings import ConfigError
from app.policy import Policy

from .cards import StreamMasker, mask_cards
from .code_check import why_blocked
from .guards import (
    WITHHELD,
    looks_like_injection,
    map_strings,
    note_truncation,
    withhold_injected,
)

# ADK's default code fence is ```tool_code. Gemini reads that in chat history
# as its own tool-call syntax and fails the next turn with
# MALFORMED_FUNCTION_CALL, so code goes in plain python fences.
PYTHON_FENCE = [("```python\n", "\n```")]

logger = logging.getLogger(__name__)

REFUSAL = "I can't help with that request."
CODE_BLOCKED = "I can't run that code. It needs something the code tool doesn't allow."


def build_model_armor() -> ModelArmorPlugin | None:
    """Return ADK's Model Armor plugin, or None when no template is set."""
    template = os.environ.get("MODEL_ARMOR_TEMPLATE")  # template id only
    if not template:
        return None
    project = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
    name = f"projects/{project}/locations/{location}/templates/{template}"
    on_failure = os.environ.get("MODEL_ARMOR_ON_FAILURE") or "allow"
    if on_failure not in ("allow", "block"):
        raise ConfigError("MODEL_ARMOR_ON_FAILURE must be allow or block.")
    return ModelArmorPlugin(
        config=ModelArmorConfig(
            prompt_template_name=name,
            tool_output_template_name=name,
            input_blocked_message=REFUSAL,
            tool_output_blocked_message=WITHHELD,
            block_on_screening_failure=on_failure == "block",
        )
    )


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
    def __init__(
        self,
        policy: Policy,
        model_armor: ModelArmorPlugin | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        super().__init__(name="screening")
        self._policy = policy
        self._audit = audit or AuditLog()
        # Called from here, not listed next to this plugin: ADK stops at the first
        # plugin that returns a result, so a listed one could be skipped.
        self._model_armor = model_armor
        self._streams: dict[str, StreamMasker] = {}

    async def before_model_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest
    ) -> LlmResponse | None:
        if looks_like_injection(_last_user_text(llm_request)):
            self._audit.record(callback_context, "prompt", "refused", "patterns")
            return _refusal()  # returning an LlmResponse skips the LLM call
        if self._model_armor:
            refusal = await self._model_armor.before_model_callback(
                callback_context=callback_context, llm_request=llm_request
            )
            if refusal:
                self._audit.record(callback_context, "prompt", "refused", "model_armor")
            return refusal
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict,
    ) -> dict | None:
        def record(outcome: str, rule: str) -> None:
            self._audit.record(
                tool_context, "tool_result", outcome, rule, tool=tool.name
            )

        screened = map_strings(result, mask_cards)
        if screened != map_strings(result, str):
            record("masked", "cards")
        if self._policy.returns_untrusted(tool.name):
            # Withhold single notes first, so one bad note does not cost the rest.
            unscreened = screened
            screened = map_strings(screened, withhold_injected)
            if screened != unscreened:
                record("withheld", "patterns")
            if self._model_armor:
                blocked = await self._model_armor.after_tool_callback(
                    tool=tool,
                    tool_args=tool_args,
                    tool_context=tool_context,
                    result=screened,
                )
                if blocked:
                    record("withheld", "model_armor")
                    return blocked
        return note_truncation(tool.name, tool_args, screened)

    async def close(self) -> None:
        if self._model_armor:
            await self._model_armor.close()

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
                self._audit.record(callback_context, "code", "blocked", "code_check")
                llm_response.content = types.Content(
                    role="model", parts=[types.Part(text=CODE_BLOCKED)]
                )
                return llm_response
        for part in llm_response.content.parts:
            if part.text:
                masked = mask(part.text)
                # A chunk also changes when digits are held back, so only the
                # complete reply shows whether a card was masked.
                if not llm_response.partial and masked != part.text:
                    self._audit.record(callback_context, "reply", "masked", "cards")
                part.text = masked
        return llm_response

    async def after_run_callback(self, *, invocation_context) -> None:
        # A cancelled stream has no complete reply to clear its masker.
        self._streams.pop(invocation_context.invocation_id, None)
