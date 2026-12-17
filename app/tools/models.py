"""
Shared data shapes for the tool system. No execution logic lives here —
just the vocabulary every tool, the registry, and the orchestrator agree
on. Keeping this separate from protocol.py (the Tool interface) and the
individual tool implementations mirrors how app/ai keeps LumiAIResponse
separate from the provider implementations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class RiskLevel(str, Enum):
    LOW = "low"        # may execute automatically
    MEDIUM = "medium"   # reserved for future tools; requires confirmation
    HIGH = "high"        # reserved for future tools; requires confirmation

    @property
    def requires_confirmation(self) -> bool:
        return self is not RiskLevel.LOW


@dataclass
class ToolCallRequest:
    """What the AI asked for — untrusted until ToolRegistry validates it."""

    tool: str
    arguments: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolResult:
    """What a tool actually did. `data` holds tool-specific structured
    output (e.g. the matched files, the timer's id); `error` is set only
    on failure. Never includes raw file contents, credentials, or
    anything the audit log shouldn't carry (see app/tools/registry.py's
    logging helper)."""

    success: bool
    tool: str
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None


class ToolValidationError(Exception):
    """Raised when a tool call's arguments don't satisfy the tool's input
    schema — missing required fields, wrong types, or values outside an
    allowed set. Distinct from execution failure (ToolResult.success=False),
    which means the tool ran but the underlying action didn't succeed."""


class UnknownToolError(Exception):
    """Raised when the AI requests a tool name that isn't registered.
    This is the hard boundary: the AI can only ever invoke tools that
    exist in ToolRegistry — there is no path from a tool name string to
    arbitrary code execution."""
