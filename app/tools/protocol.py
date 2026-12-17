"""
Tool: the interface every tool implements. A tool declares its own input
schema and validates against it itself — the registry doesn't know the
shape of any particular tool's arguments, it only knows every tool can
validate_arguments() and execute().

Schema format is deliberately simple (a dict of field specs), not a
dependency on jsonschema or similar — three tools with a handful of
fields each don't need a schema library, and keeping this dependency-free
matches the project's "no overengineering" instruction.
"""

from __future__ import annotations

from typing import Any, Dict, Protocol

from app.tools.models import RiskLevel, ToolResult, ToolValidationError

# Field spec shape: {"type": "string"|"integer"|"boolean", "required": bool,
# "enum": Optional[list]} — enough for these three tools' arguments.
InputSchema = Dict[str, Dict[str, Any]]


class Tool(Protocol):
    name: str                # stable, dotted: "browser.open_url"
    description: str         # shown to the AI so it knows when to use this
    risk_level: RiskLevel
    input_schema: InputSchema

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Returns a cleaned copy of arguments, or raises ToolValidationError."""
        ...

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        """Arguments are assumed already validated. Never raises for
        ordinary failure — returns ToolResult(success=False, error=...)
        instead, so the orchestrator never needs a second exception path
        on top of validate_arguments()."""
        ...


def validate_against_schema(schema: InputSchema, arguments: Dict[str, Any], tool_name: str) -> Dict[str, Any]:
    """Shared validation helper — every tool's validate_arguments() can
    delegate here instead of hand-rolling the same checks three times."""
    if not isinstance(arguments, dict):
        raise ToolValidationError(f"{tool_name}: arguments must be an object")

    cleaned: Dict[str, Any] = {}

    for field_name, spec in schema.items():
        present = field_name in arguments and arguments[field_name] is not None
        if spec.get("required") and not present:
            raise ToolValidationError(f"{tool_name}: missing required argument '{field_name}'")
        if not present:
            continue

        value = arguments[field_name]
        expected_type = spec.get("type")

        if expected_type == "string" and not isinstance(value, str):
            raise ToolValidationError(f"{tool_name}: '{field_name}' must be a string")
        if expected_type == "integer" and not isinstance(value, int):
            raise ToolValidationError(f"{tool_name}: '{field_name}' must be an integer")
        if expected_type == "boolean" and not isinstance(value, bool):
            raise ToolValidationError(f"{tool_name}: '{field_name}' must be a boolean")

        allowed = spec.get("enum")
        if allowed is not None and value not in allowed:
            raise ToolValidationError(f"{tool_name}: '{field_name}' must be one of {allowed}")

        cleaned[field_name] = value

    # Reject unexpected fields outright rather than silently ignoring them
    # — an AI (or a malformed response) sending fields outside the schema
    # is a sign something's wrong, not something to paper over.
    unexpected = set(arguments.keys()) - set(schema.keys())
    if unexpected:
        raise ToolValidationError(f"{tool_name}: unexpected argument(s) {sorted(unexpected)}")

    return cleaned
