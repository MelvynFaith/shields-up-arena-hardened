"""Enforce who can call which tool with which arguments, outside the model."""

from __future__ import annotations

from typing import Any

from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from app.auth.settings import AuthSettings

from .guards import check_tool_call


class CallerScopePlugin(BasePlugin):
    def __init__(self, settings: AuthSettings | None = None) -> None:
        super().__init__(name="caller_scope")
        self._settings = settings or AuthSettings.from_env()

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict | None:
        # Returning a dict skips the tool and hands that dict to the model.
        user_id = tool_context.user_id
        role = self._settings.role_for(user_id)
        return check_tool_call(role, tool.name, tool_args, user_id)
