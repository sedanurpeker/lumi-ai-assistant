"""
TrayManager wraps pystray. Import of pystray itself is deferred into
start() rather than done at module top level — on a system with no
tray/display backend (confirmed during this project's own development:
pystray fails to import at all without a GTK backend present), a
top-level `import pystray` would crash the entire desktop package before
anything else even ran. Deferring it means the rest of the desktop shell
(server, window) can still work even if the tray genuinely cannot.

Every menu item performs a real action against the existing app — no
placeholder entries.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

logger = logging.getLogger("lumi.desktop.tray")


class TrayUnavailableError(Exception):
    """Raised when the tray icon could not be created — missing
    backend, missing display, or similar environment limitation."""


class TrayManager:
    def __init__(
        self,
        on_open: Callable[[], None],
        on_chat: Callable[[], None],
        on_timers: Callable[[], None],
        on_settings: Callable[[], None],
        on_exit: Callable[[], None],
        icon_path: Optional[str] = None,
    ):
        self.on_open = on_open
        self.on_chat = on_chat
        self.on_timers = on_timers
        self.on_settings = on_settings
        self.on_exit = on_exit
        self.icon_path = icon_path
        self._icon = None

    def start(self) -> None:
        """Builds and runs the tray icon. Must be called from a
        background thread (pystray's run() blocks). Raises
        TrayUnavailableError on any failure; callers must catch this and
        continue without a tray rather than crashing Lumi."""
        try:
            import pystray
            from PIL import Image
        except Exception as e:
            raise TrayUnavailableError(f"Tray backend unavailable: {e}") from e

        try:
            image = self._load_icon_image(Image)
            menu = pystray.Menu(
                pystray.MenuItem("🌙 Open Lumi", lambda: self.on_open(), default=True),
                pystray.MenuItem("💬 Chat with Lumi", lambda: self.on_chat()),
                pystray.MenuItem("⏱ Active Timers", lambda: self.on_timers()),
                pystray.MenuItem("⚙ Settings", lambda: self.on_settings()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("❌ Exit Lumi", lambda: self.on_exit()),
            )
            self._icon = pystray.Icon("lumi", image, "Lumi", menu)
            self._icon.run()  # blocks until stop() is called
        except Exception as e:
            raise TrayUnavailableError(f"Failed to start tray icon: {e}") from e

    def _load_icon_image(self, Image):
        if self.icon_path:
            try:
                return Image.open(self.icon_path)
            except Exception:
                logger.warning("Could not load tray icon at %s; using a generated placeholder.", self.icon_path)
        # A small generated icon so the tray still works with zero asset
        # dependencies — a simple filled circle in Lumi's violet.
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        try:
            from PIL import ImageDraw

            draw = ImageDraw.Draw(image)
            draw.ellipse((4, 4, 60, 60), fill=(141, 110, 232, 255))
        except Exception:
            pass
        return image

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                logger.exception("Error stopping tray icon (non-fatal, continuing shutdown)")
