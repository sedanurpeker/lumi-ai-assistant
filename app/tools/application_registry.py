"""
Server-side allowlist of application keys the AI is allowed to request
by NAME — never a path. The executable path behind each key is resolved
here, from configuration and safe OS lookups only. The AI can say
"vscode"; it can never say "C:\\whatever\\malware.exe" and have that
accepted, because arguments.application must match one of these keys
exactly (enforced by the tool's input_schema enum, validated by
app/tools/protocol.py before this module is ever consulted).

Resolution order per key:
1. An explicit override from environment (APP_PATH_<KEY>), for a real
   install location that doesn't match the defaults below.
2. A platform-appropriate default candidate list.
3. shutil.which() — PATH-based lookup for anything installed as a
   normal command.
If nothing resolves, the key is reported as "not installed" rather than
guessed at or left to fail unpredictably later.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class AppEntry:
    key: str
    display_name: str
    windows_candidates: List[str]
    other_candidates: List[str]  # for this project's own Linux dev/test verification only


# Deliberately small — "a small, useful, secure initial set", not dozens
# of apps. Expand later once this pattern is proven.
_APP_TABLE: Dict[str, AppEntry] = {
    "vscode": AppEntry(
        "vscode", "Visual Studio Code",
        windows_candidates=[
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"%ProgramFiles%\Microsoft VS Code\Code.exe",
        ],
        other_candidates=["code"],
    ),
    "chrome": AppEntry(
        "chrome", "Google Chrome",
        windows_candidates=[
            r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
            r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        ],
        other_candidates=["google-chrome", "chromium", "chromium-browser"],
    ),
    "edge": AppEntry(
        "edge", "Microsoft Edge",
        windows_candidates=[r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"],
        other_candidates=["microsoft-edge"],
    ),
    "notepad": AppEntry(
        "notepad", "Notepad",
        windows_candidates=[r"%SystemRoot%\System32\notepad.exe"],
        other_candidates=["gedit", "nano", "kate"],
    ),
    "calculator": AppEntry(
        "calculator", "Calculator",
        windows_candidates=[r"%SystemRoot%\System32\calc.exe"],
        other_candidates=["gnome-calculator", "kcalc"],
    ),
    "explorer": AppEntry(
        "explorer", "File Explorer",
        windows_candidates=[r"%SystemRoot%\explorer.exe"],
        other_candidates=["nautilus", "dolphin", "xdg-open"],
    ),
}


def allowed_application_keys() -> List[str]:
    return list(_APP_TABLE.keys())


def resolve_application_path(key: str) -> Optional[str]:
    """Returns an absolute, ready-to-launch executable path, or None if
    the application couldn't be found on this machine — never raises,
    never guesses, never returns a path that wasn't actually verified
    to exist (via os.path.isfile) or resolved via shutil.which."""
    entry = _APP_TABLE.get(key)
    if entry is None:
        return None

    override = os.environ.get(f"APP_PATH_{key.upper()}")
    if override and os.path.isfile(override):
        return override

    candidates = entry.windows_candidates if sys.platform == "win32" else entry.other_candidates

    for candidate in candidates:
        expanded = os.path.expandvars(candidate)
        if os.path.isabs(expanded) and os.path.isfile(expanded):
            return expanded
        found = shutil.which(expanded)
        if found:
            return found

    return None


def display_name(key: str) -> str:
    entry = _APP_TABLE.get(key)
    return entry.display_name if entry else key
