"""
Desktop-specific configuration, kept deliberately separate from
app.config.Config — the web app must remain fully usable without ever
importing this module. Reads from the same .env file (python-dotenv is
already loaded by app.config on first import).

Only settings that are genuinely needed for this phase — no "Start with
Windows" or similar not-yet-implemented options here, per the spec's own
instruction not to build a settings system ahead of real functionality.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

DEFAULT_PORT = 5000
DEFAULT_HOTKEY = "ctrl+shift+l"


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)))


def _env_bool(name: str, default: bool) -> bool:
    default_str = "true" if default else "false"
    return os.environ.get(name, default_str).lower() == "true"


def _env_str(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class DesktopConfig:
    # 127.0.0.1 only — never configurable to 0.0.0.0, and deliberately
    # not read from os.environ at all (unlike every other field here) so
    # there is no environment variable that could ever change it. See
    # desktop/server_runner.py for where this is enforced again in code.
    host: str = "127.0.0.1"

    # Each of these uses default_factory, not a bare default expression —
    # a bare `= int(os.environ.get(...))` is evaluated exactly ONCE, at
    # class-definition time (module import), so a test (or any caller)
    # changing the environment afterward would have no effect on
    # subsequently-constructed instances. default_factory re-runs the
    # lambda on every DesktopConfig() call, which is what "configurable
    # via .env" actually requires. (Same class of bug as the one fixed in
    # app/memory/lifecycle.py during Phase 2.5 — caught here by a test
    # written specifically to verify env-configurability, not assumed.)
    port: int = field(default_factory=lambda: _env_int("DESKTOP_PORT", DEFAULT_PORT))
    hotkey: str = field(default_factory=lambda: _env_str("DESKTOP_HOTKEY", DEFAULT_HOTKEY))
    notifications_enabled: bool = field(default_factory=lambda: _env_bool("DESKTOP_NOTIFICATIONS_ENABLED", True))
    start_minimized: bool = field(default_factory=lambda: _env_bool("DESKTOP_START_MINIMIZED", False))
    window_title: str = "Lumi"
    window_width: int = field(default_factory=lambda: _env_int("DESKTOP_WINDOW_WIDTH", 420))
    window_height: int = field(default_factory=lambda: _env_int("DESKTOP_WINDOW_HEIGHT", 720))

    # How often the desktop layer polls TimerService for completions, in
    # seconds. Low-frequency by design — a timer notification a few
    # seconds late is completely fine for this use case.
    timer_poll_interval_seconds: int = field(default_factory=lambda: _env_int("DESKTOP_TIMER_POLL_SECONDS", 5))


def get_desktop_config() -> DesktopConfig:
    return DesktopConfig()
