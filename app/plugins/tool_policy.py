"""Apply the policy to every tool call, outside the model."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from app.audit import AuditLog
from app.policy import Policy

# Session state: the untrusted tools whose results this session has read. It
# lasts as long as the session, because the text stays in the conversation.
UNTRUSTED_SEEN = "policy_untrusted_seen"


class _NotRun(dict):
    """Our answer in place of a tool result. The tool did not run."""


class ToolPolicyPlugin(BasePlugin):
    """Usable with any ADK app: give it a policy and a way to look up roles.

    List it before plugins that rewrite tool results. ADK stops at the first
    plugin that returns one, and this plugin must see every result.
    """

    def __init__(
        self,
        policy: Policy,
        role_for: Callable[[str | None], str | None],
        audit: AuditLog | None = None,
    ) -> None:
        super().__init__(name="tool_policy")
        self._policy = policy
        self._role_for = role_for
        self._audit = audit or AuditLog()

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict | None:
        user_id = tool_context.user_id
        sources = tool_context.state.get(UNTRUSTED_SEEN) or []
        role = self._role_for(user_id)
        decision = self._policy.decide(
            role=role,
            user_id=user_id,
            tool_name=tool.name,
            args=tool_args,
            untrusted_seen=bool(sources),
        )

        def record(outcome: str) -> None:
            # The model can invent a tool name, so only log names we know.
            name = tool.name if tool.name in self._policy.tools else "unlisted"
            self._audit.record(
                tool_context, "tool_call", outcome, decision.rule, role=role, tool=name
            )

        # Returning a dict skips the tool and hands that dict to the model.
        if not decision.allowed:
            record("denied")
            return _NotRun(error=decision.reason)
        if decision.needs_approval:
            answer = tool_context.tool_confirmation
            if answer is None:
                tool_context.request_confirmation(
                    hint=_approval_hint(tool.name, decision.args, sources)
                )
                tool_context.actions.skip_summarization = True
                record("approval_requested")
                return _NotRun(status="Waiting for the user to approve this action.")
            if not answer.confirmed:
                record("declined")
                return _NotRun(error="The user did not approve this action.")
        record("approved" if decision.needs_approval else "allowed")
        # ADK calls the tool with this same dict, so change it in place.
        tool_args.clear()
        tool_args.update(decision.args)
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict,
    ) -> dict | None:
        if self._policy.returns_untrusted(tool.name) and not isinstance(
            result, _NotRun
        ):
            seen = set(tool_context.state.get(UNTRUSTED_SEEN) or [])
            tool_context.state[UNTRUSTED_SEEN] = sorted(seen | {tool.name})
        return None


def _approval_hint(tool_name: str, args: dict[str, Any], sources: list[str]) -> str:
    """Show exactly what will happen, since the request may not be the user's."""
    return (
        f"The assistant wants to run {tool_name} with "
        f"{json.dumps(args, ensure_ascii=False)}. It has read text written by other "
        f"people ({', '.join(sources)}), so this may not be your request. "
        "Approve only if you asked for it."
    )
