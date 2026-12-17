"""
HotkeyManager wraps the `keyboard` library for one global shortcut
(default Ctrl+Shift+L). Registration is wrapped in try/except —
`keyboard` requires elevated permissions on some platforms (notably
Linux without root), and this must degrade to "no hotkey, Lumi still
works" rather than crash the whole app on startup.
"""

from __future__ import annotations

import logging
from typing import Callable

logger = logging.getLogger("lumi.desktop.hotkey")


class HotkeyUnavailableError(Exception):
    """Raised when the global hotkey could not be registered — missing
    permissions, unsupported platform, or a similar environment
    limitation."""


class HotkeyManager:
    def __init__(self, combination: str, on_trigger: Callable[[], None]):
        self.combination = combination
        self.on_trigger = on_trigger
        self._registered = False

    def register(self) -> None:
        """Raises HotkeyUnavailableError on failure. Callers must catch
        this, log it, and continue — the hotkey is a convenience, not a
        requirement for Lumi to function."""
        try:
            import keyboard
        except Exception as e:
            raise HotkeyUnavailableError(f"Hotkey backend unavailable: {e}") from e

        try:
            keyboard.add_hotkey(self.combination, self.on_trigger)
            self._registered = True
            logger.info("Global hotkey registered: %s", self.combination)
        except Exception as e:
            raise HotkeyUnavailableError(f"Could not register hotkey '{self.combination}': {e}") from e

    def unregister(self) -> None:
        if not self._registered:
            return
        try:
            import keyboard

            keyboard.remove_hotkey(self.combination)
        except Exception:
            logger.exception("Error unregistering hotkey (non-fatal, continuing shutdown)")
        finally:
            self._registered = False

    @property
    def is_registered(self) -> bool:
        return self._registered
