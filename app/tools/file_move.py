"""
FileMoveTool: moves a file from one allowlisted root to another (or
within the same root). This is a MEDIUM-risk, potentially destructive
action (see app/permissions/) — it never executes on its own; the
orchestrator gates it behind explicit user confirmation before
ToolRegistry.validate_and_execute ever reaches this tool's execute().

Safety properties, same allowlisting model as every other filesystem
tool (app/tools/filesystem_safety.py):
- Source and destination roots are both chosen from the fixed known-key
  set, never a raw path.
- Both resolved paths are re-verified to stay inside their respective
  allowed roots.
- Never overwrites an existing file at the destination — returns a
  clear failure instead, so nothing is silently lost.
"""

from __future__ import annotations

import os
import shutil
from typing import Any, Dict, List, Optional

from app.tools.filesystem_safety import AllowedRoot, default_allowed_roots, resolve_safe_path, safe_join_name, PathSecurityError
from app.tools.models import RiskLevel, ToolResult
from app.tools.protocol import validate_against_schema, InputSchema


class FileMoveTool:
    name = "file.move"
    description = (
        "Move a file from one allowed location to another (Downloads/Documents). "
        "Never overwrites an existing file. Requires the person's confirmation before running."
    )
    risk_level = RiskLevel.MEDIUM

    def __init__(self, allowed_roots: Optional[List[AllowedRoot]] = None):
        self.allowed_roots = allowed_roots if allowed_roots is not None else default_allowed_roots()
        self._roots_by_key = {r.key: r for r in self.allowed_roots}

    @property
    def input_schema(self) -> InputSchema:
        keys = list(self._roots_by_key.keys()) or ["downloads", "documents"]
        return {
            "root": {"type": "string", "required": True, "enum": keys},
            "path": {"type": "string", "required": True},
            "destination_root": {"type": "string", "required": True, "enum": keys},
            "destination_name": {"type": "string", "required": False},
        }

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        source_root = self._roots_by_key.get(arguments["root"])
        dest_root = self._roots_by_key.get(arguments["destination_root"])

        if source_root is None or dest_root is None:
            return ToolResult(success=False, tool=self.name, error="One of those locations isn't available on this machine.")

        try:
            source_real = resolve_safe_path(source_root, arguments["path"])
        except PathSecurityError as e:
            return ToolResult(success=False, tool=self.name, error=str(e))

        if not os.path.isfile(source_real):
            return ToolResult(success=False, tool=self.name, error="I couldn't find that file.")

        filename = arguments.get("destination_name") or os.path.basename(source_real)
        dest_root_real = os.path.realpath(dest_root.path)

        try:
            dest_real = safe_join_name(dest_root, dest_root_real, filename)
        except PathSecurityError as e:
            return ToolResult(success=False, tool=self.name, error=str(e))

        if os.path.exists(dest_real):
            return ToolResult(
                success=False,
                tool=self.name,
                error=f"A file named '{filename}' already exists there — I won't overwrite it.",
            )

        try:
            shutil.move(source_real, dest_real)
        except Exception as e:
            return ToolResult(success=False, tool=self.name, error=f"I couldn't move that file: {e}")

        return ToolResult(
            success=True,
            tool=self.name,
            data={"name": filename, "from_root": arguments["root"], "to_root": arguments["destination_root"], "path": dest_real},
        )
