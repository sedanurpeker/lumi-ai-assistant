"""
FileRenameTool: renames a file within its existing allowlisted root.
MEDIUM-risk, same as file.move — gated behind explicit user confirmation
by the orchestrator, never auto-executed.

The new name is validated to contain no path separators (so it can't be
used to smuggle a relocation disguised as a rename) and the resolved
destination is re-verified to stay inside the same root, using the
shared filesystem_safety model every filesystem tool in this project uses.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from app.tools.filesystem_safety import AllowedRoot, default_allowed_roots, resolve_safe_path, safe_join_name, PathSecurityError
from app.tools.models import RiskLevel, ToolResult
from app.tools.protocol import validate_against_schema, InputSchema


class FileRenameTool:
    name = "file.rename"
    description = (
        "Rename a file within its current location (Downloads/Documents). "
        "Never overwrites an existing file. Requires the person's confirmation before running."
    )
    risk_level = RiskLevel.MEDIUM

    def __init__(self, allowed_roots: Optional[List[AllowedRoot]] = None):
        self.allowed_roots = allowed_roots if allowed_roots is not None else default_allowed_roots()
        self._roots_by_key = {r.key: r for r in self.allowed_roots}

    @property
    def input_schema(self) -> InputSchema:
        return {
            "root": {"type": "string", "required": True, "enum": list(self._roots_by_key.keys()) or ["downloads", "documents"]},
            "path": {"type": "string", "required": True},
            "new_name": {"type": "string", "required": True},
        }

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        root = self._roots_by_key.get(arguments["root"])
        if root is None:
            return ToolResult(success=False, tool=self.name, error=f"'{arguments['root']}' isn't an available location on this machine.")

        try:
            source_real = resolve_safe_path(root, arguments["path"])
        except PathSecurityError as e:
            return ToolResult(success=False, tool=self.name, error=str(e))

        if not os.path.isfile(source_real):
            return ToolResult(success=False, tool=self.name, error="I couldn't find that file.")

        new_name = arguments["new_name"].strip()
        if not new_name:
            return ToolResult(success=False, tool=self.name, error="That new name isn't valid.")

        directory_real = os.path.dirname(source_real)

        try:
            dest_real = safe_join_name(root, directory_real, new_name)
        except PathSecurityError as e:
            return ToolResult(success=False, tool=self.name, error=str(e))

        if os.path.exists(dest_real):
            return ToolResult(
                success=False,
                tool=self.name,
                error=f"A file named '{new_name}' already exists there — I won't overwrite it.",
            )

        try:
            os.rename(source_real, dest_real)
        except Exception as e:
            return ToolResult(success=False, tool=self.name, error=f"I couldn't rename that file: {e}")

        return ToolResult(
            success=True,
            tool=self.name,
            data={"old_name": os.path.basename(source_real), "new_name": new_name, "path": dest_real},
        )
