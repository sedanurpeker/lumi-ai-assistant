"""
FileOpenTool: opens a specific file with the OS's default handler for
it (e.g. a PDF opens in the default PDF viewer) — never reads or
executes the file's contents itself, and never accepts a raw filesystem
path without validating it against the same allowlisted-root model
FileSearchTool uses (app/tools/filesystem_safety.py).

The `path` argument is expected to be either a path already returned by
a prior file.search call, or a relative filename within the given root
— either way it's resolved and re-verified here, never trusted as-is.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

from app.tools.filesystem_safety import AllowedRoot, default_allowed_roots, resolve_safe_path, PathSecurityError
from app.tools.models import RiskLevel, ToolResult
from app.tools.protocol import validate_against_schema, InputSchema


class FileOpenTool:
    name = "file.open"
    description = (
        "Open a specific file (found via file.search, or by name) with its default "
        "application — e.g. a PDF opens in the default PDF viewer. Only files inside "
        "the person's Downloads or Documents folder can be opened."
    )
    risk_level = RiskLevel.LOW

    def __init__(self, allowed_roots: Optional[List[AllowedRoot]] = None):
        self.allowed_roots = allowed_roots if allowed_roots is not None else default_allowed_roots()
        self._roots_by_key = {r.key: r for r in self.allowed_roots}

    @property
    def input_schema(self) -> InputSchema:
        return {
            "root": {"type": "string", "required": True, "enum": list(self._roots_by_key.keys()) or ["downloads", "documents"]},
            "path": {"type": "string", "required": True},
        }

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        root_key = arguments["root"]
        candidate = arguments["path"]

        root = self._roots_by_key.get(root_key)
        if root is None:
            return ToolResult(success=False, tool=self.name, error=f"'{root_key}' isn't an available location on this machine.")

        try:
            real_path = resolve_safe_path(root, candidate)
        except PathSecurityError as e:
            return ToolResult(success=False, tool=self.name, error=str(e))

        if not os.path.isfile(real_path):
            return ToolResult(success=False, tool=self.name, error="I couldn't find that file.")

        try:
            if sys.platform == "win32":
                os.startfile(real_path)  # noqa: Windows-only stdlib "open with default app", not a shell
            elif sys.platform == "darwin":
                subprocess.Popen(["open", real_path], shell=False)
            else:
                subprocess.Popen(["xdg-open", real_path], shell=False)
        except Exception as e:
            return ToolResult(success=False, tool=self.name, error=f"I found the file but couldn't open it: {e}")

        return ToolResult(success=True, tool=self.name, data={"path": real_path, "name": os.path.basename(real_path)})
