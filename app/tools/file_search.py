"""
FileSearchTool: searches within explicitly allowlisted directories only.
No arbitrary path from the AI is ever used directly as a search root —
the AI can only pick from a fixed set of known root *keys* ("downloads",
"documents"); the actual filesystem paths behind those keys come from
server-side config, never from model output.

Security properties are shared with file.open/file.move/file.rename via
app/tools/filesystem_safety.py — see that module's docstring for the
full description of the allowlisting/realpath-prefix-check model.

Search only. No read, no write, no delete, no execute. Only metadata
(name, path, size, modified time) is ever returned — file contents are
never touched. Results are capped so a broad query can't return an
unbounded dump.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.tools.filesystem_safety import AllowedRoot, default_allowed_roots, real_root, is_inside_root
from app.tools.models import RiskLevel, ToolResult
from app.tools.protocol import validate_against_schema, InputSchema

MAX_RESULTS = 50
MAX_DEPTH = 4  # how many directory levels deep to search, keeps large trees bounded

# Re-exported for backward compatibility with any existing import of
# `from app.tools.file_search import AllowedRoot, default_allowed_roots`.
__all__ = ["FileSearchTool", "AllowedRoot", "default_allowed_roots"]


class FileSearchTool:
    name = "file.search"
    description = (
        "Search for files by name and/or extension within the person's Downloads or "
        "Documents folder. Returns file metadata only — never reads file contents."
    )
    risk_level = RiskLevel.LOW

    def __init__(self, allowed_roots: Optional[List[AllowedRoot]] = None):
        self.allowed_roots = allowed_roots if allowed_roots is not None else default_allowed_roots()
        self._roots_by_key = {r.key: r for r in self.allowed_roots}

    @property
    def input_schema(self) -> InputSchema:
        return {
            "root": {"type": "string", "required": True, "enum": list(self._roots_by_key.keys()) or ["downloads", "documents"]},
            "query": {"type": "string", "required": False},
            "extension": {"type": "string", "required": False},
        }

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        root_key = arguments["root"]
        query = (arguments.get("query") or "").strip().lower()
        extension = (arguments.get("extension") or "").strip().lower().lstrip(".")

        root = self._roots_by_key.get(root_key)
        if root is None:
            return ToolResult(
                success=False,
                tool=self.name,
                error=f"'{root_key}' isn't an available search location on this machine.",
            )

        allowed_real_root = real_root(root)
        matches = []

        for dirpath, dirnames, filenames in os.walk(allowed_real_root):
            depth = dirpath[len(allowed_real_root):].count(os.sep)
            if depth >= MAX_DEPTH:
                dirnames[:] = []  # don't descend further

            for filename in filenames:
                if query and query not in filename.lower():
                    continue
                if extension and not filename.lower().endswith(f".{extension}"):
                    continue

                full_path = os.path.join(dirpath, filename)
                real_path = os.path.realpath(full_path)

                # The security check: even with a symlink inside the
                # allowed root, the resolved real path must still be
                # inside the resolved real root.
                if not is_inside_root(real_path, allowed_real_root):
                    continue

                try:
                    stat = os.stat(real_path)
                except OSError:
                    continue

                matches.append(
                    {
                        "name": filename,
                        "path": real_path,
                        "size": stat.st_size,
                        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    }
                )

                if len(matches) >= MAX_RESULTS:
                    break
            if len(matches) >= MAX_RESULTS:
                break

        return ToolResult(success=True, tool=self.name, data={"matches": matches, "root": root_key})
