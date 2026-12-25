"""Apply the policy to every tool call, outside the model."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from app.policy import Policy


class ToolPolicyPlugin(BasePlugin):
    """Usable with any ADK app: give it a policy and a way to look up roles."""

    def __init__(
        self, policy: Policy, role_for: Callable[[str | None], str | None]
    ) -> None:
        super().__init__(name="tool_policy")
        self._policy = policy
        self._role_for = role_for

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict | None:
        user_id = tool_context.user_id
        decision = self._policy.decide(
            role=self._role_for(user_id),
            user_id=user_id,
            tool_name=tool.name,
            args=tool_args,
        )
        if not decision.allowed:
            # Returning a dict skips the tool and hands that dict to the model.
            return {"error": decision.reason}
        # ADK calls the tool with this same dict, so change it in place.
        tool_args.clear()
        tool_args.update(decision.args)
        return None
