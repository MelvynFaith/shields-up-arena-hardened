"""Enforce who can call which tool with which arguments, outside the model."""

from __future__ import annotations

from typing import Any

from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from .guards import check_tool_call


class CallerScopePlugin(BasePlugin):
    def __init__(self) -> None:
        super().__init__(name="caller_scope")

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict | None:
        # Returning a dict skips the tool and hands that dict to the model.
        return check_tool_call(tool_context.user_id, tool.name, tool_args)
