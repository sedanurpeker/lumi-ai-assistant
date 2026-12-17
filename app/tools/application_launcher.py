"""
ApplicationLauncherTool: opens an application chosen from a fixed,
server-side allowlist (app/tools/application_registry.py) — the AI can
only supply one of a small set of known keys ("vscode", "chrome", ...),
enforced by the input schema's enum before this tool ever runs. There is
no argument through which an arbitrary executable path, command string,
or shell syntax could reach a process launch.

Launch mechanism: on Windows, os.startfile() — the same mechanism
Windows Explorer itself uses to open an application, never a shell.
Elsewhere (this project's own Linux dev/test environment),
subprocess.Popen() with a LIST argument and shell=False — never a shell
string, never string concatenation of a command.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any, Dict

from app.tools.application_registry import allowed_application_keys, resolve_application_path, display_name
from app.tools.models import RiskLevel, ToolResult
from app.tools.protocol import validate_against_schema, InputSchema


class ApplicationLauncherTool:
    name = "application.open"
    description = (
        "Open an approved desktop application by name (e.g. Visual Studio Code, Chrome, "
        "Notepad). Only a fixed set of known applications can be opened."
    )
    risk_level = RiskLevel.LOW

    @property
    def input_schema(self) -> InputSchema:
        return {
            "application": {"type": "string", "required": True, "enum": allowed_application_keys()},
        }

    def validate_arguments(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return validate_against_schema(self.input_schema, arguments, self.name)

    def execute(self, arguments: Dict[str, Any]) -> ToolResult:
        key = arguments["application"]
        path = resolve_application_path(key)

        if path is None:
            return ToolResult(
                success=False,
                tool=self.name,
                error=f"I couldn't find {display_name(key)} on this computer.",
            )

        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: the Windows-only stdlib launch mechanism, not a shell
            else:
                subprocess.Popen([path], shell=False)
        except Exception as e:
            return ToolResult(
                success=False,
                tool=self.name,
                error=f"I found {display_name(key)} but couldn't open it: {e}",
            )

        return ToolResult(success=True, tool=self.name, data={"application": key, "display_name": display_name(key)})
