"""
ToolRegistry: the single hard boundary between "the AI said a tool name"
and "a tool actually ran." Nothing else in the codebase is allowed to
execute a tool directly — ConversationOrchestrator always goes through
this registry, so there is exactly one place that decides whether a
requested tool exists and one place that logs every execution.

This is also where the AI's tool-awareness comes from: describe_for_prompt()
generates the tool list the system prompt shows the model, from the same
registered tools that will actually be invoked — no separate hardcoded
list to drift out of sync.
"""

from __future__ import annotations

import logging
import time
from typing import Dict, List

from app.tools.models import ToolResult, UnknownToolError
from app.tools.protocol import Tool

logger = logging.getLogger("lumi.tools")


class ToolRegistry:
    def __init__(self):
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise UnknownToolError(f"Unknown tool: '{name}'")
        return tool

    def list_tools(self) -> List[Tool]:
        return list(self._tools.values())

    def describe_for_prompt(self) -> str:
        """A short, model-readable description of every registered tool —
        used by app/ai/prompt.py so the AI knows what it can actually
        call, including risk level so it understands which actions need
        the person's explicit permission first. Sourced live from the
        registry, not duplicated by hand."""
        lines = []
        for tool in self._tools.values():
            required = [f for f, spec in tool.input_schema.items() if spec.get("required")]
            optional = [f for f, spec in tool.input_schema.items() if not spec.get("required")]
            args_desc = f"required: {required}" + (f", optional: {optional}" if optional else "")
            risk_note = " [needs the person's permission first]" if tool.risk_level.requires_confirmation else ""
            lines.append(f"- {tool.name}: {tool.description} ({args_desc}){risk_note}")
        return "\n".join(lines)

    def validate(self, name: str, arguments: dict) -> dict:
        """Validates without executing — used when the caller (the
        orchestrator, via PermissionManager) needs to know the request is
        well-formed before deciding whether to auto-execute (LOW risk) or
        create a permission request (MEDIUM/HIGH). Raises the same
        UnknownToolError / ToolValidationError validate_and_execute does."""
        tool = self.get(name)
        return tool.validate_arguments(arguments)

    def validate_and_execute(self, name: str, arguments: dict) -> ToolResult:
        """Validates arguments against the tool's own schema, executes,
        and logs a structured audit event either way. This is the only
        method that should ever run a tool — see module docstring."""
        tool = self.get(name)  # raises UnknownToolError if not registered

        validated = tool.validate_arguments(arguments)  # raises ToolValidationError if invalid

        start = time.monotonic()
        result = tool.execute(validated)
        duration_ms = round((time.monotonic() - start) * 1000, 1)

        self._log_execution(tool.name, validated, result, duration_ms)
        return result

    def _log_execution(self, tool_name: str, arguments: dict, result: ToolResult, duration_ms: float) -> None:
        # Sanitized: arguments here already passed schema validation (only
        # known, typed fields), and ToolResult.data is tool-authored
        # structured output, not raw file contents or credentials — see
        # each tool's docstring for what it does and doesn't return.
        logger.info(
            "tool_execution tool=%s success=%s duration_ms=%s arguments=%s error=%s",
            tool_name,
            result.success,
            duration_ms,
            arguments,
            result.error,
        )
