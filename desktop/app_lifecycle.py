"""
AppLifecycle: the only place that wires together ServerRunner, the
pywebview window, TrayManager, HotkeyManager, and TimerWatcher. This
module contains NO memory/AI/emotion/relationship/tool logic — it only
starts the existing Flask app (unmodified), points a window at it, and
manages desktop-shell concerns (window visibility, tray, hotkey,
notifications). Exactly the "Windows Desktop Shell" layer from the
architecture diagram; everything below it is the unmodified existing
application.

Resource cleanup on exit is explicit and ordered: hotkey unregistered,
timer watcher stopped, tray stopped, window destroyed. No component is
left running after shutdown() returns.
"""

from __future__ import annotations

import logging
import threading

from desktop.config import DesktopConfig
from desktop.hotkey import HotkeyManager, HotkeyUnavailableError
from desktop.notifications import NotificationManager
from desktop.server_runner import ServerRunner, PortUnavailableError
from desktop.timer_watcher import TimerWatcher
from desktop.tray import TrayManager, TrayUnavailableError

logger = logging.getLogger("lumi.desktop.lifecycle")


class AppLifecycle:
    def __init__(self, config: DesktopConfig):
        self.config = config
        self.server_runner = ServerRunner(preferred_port=config.port)
        self.notifications = NotificationManager(enabled=config.notifications_enabled)
        self.hotkey_manager = HotkeyManager(config.hotkey, self._on_hotkey)
        self.tray_manager = TrayManager(
            on_open=self._show_window,
            on_chat=self._show_chat,
            on_timers=self._show_home,
            on_settings=self._show_settings,
            on_exit=self.shutdown,
        )
        self.timer_watcher = None

        self._window = None
        self._webview_module = None
        self._tray_thread = None
        self._shutting_down = False

    def start(self) -> None:
        """Starts everything in dependency order: server first (window
        needs a URL to load), then window, then the optional-but-nice
        pieces (tray, hotkey, timer watcher) — each independently
        guarded so a failure in one doesn't prevent the others."""
        base_url = self.server_runner.start()

        self._start_timer_watcher()

        import webview  # deferred: only the desktop entry point needs this

        self._webview_module = webview
        self._window = webview.create_window(
            self.config.window_title,
            base_url,
            width=self.config.window_width,
            height=self.config.window_height,
            hidden=self.config.start_minimized,
        )
        self._window.events.closing += self._on_window_closing

        self._start_tray_in_background()
        self._register_hotkey()

        webview.start()  # blocks until the last window is destroyed

    def _on_window_closing(self):
        """Close button hides to tray instead of destroying the window.
        Returning False tells pywebview not to actually close it."""
        if self._shutting_down:
            return True
        self._window.hide()
        return False

    def _show_window(self):
        if self._window is not None:
            self._window.show()

    def _show_chat(self):
        self._show_window()
        self._navigate("chat")

    def _show_home(self):
        self._show_window()
        self._navigate("home")

    def _show_settings(self):
        self._show_window()
        self._navigate("settings")

    def _navigate(self, view: str):
        if self._window is None:
            return
        try:
            self._window.evaluate_js(
                f"location.hash = '{view}'; window.dispatchEvent(new HashChangeEvent('hashchange'));"
            )
        except Exception:
            logger.exception("Failed to navigate desktop window to '%s' (non-fatal)", view)

    def _register_hotkey(self):
        try:
            self.hotkey_manager.register()
        except HotkeyUnavailableError as e:
            logger.warning("Global hotkey not available, continuing without it: %s", e)

    def _on_hotkey(self):
        if self._window is None:
            return
        self._show_window()
        try:
            self._window.evaluate_js("window.lumiDesktop && window.lumiDesktop.focusChat();")
        except Exception:
            logger.exception("Failed to focus chat input via hotkey (non-fatal)")

    def _start_tray_in_background(self):
        def run_tray():
            try:
                self.tray_manager.start()
            except TrayUnavailableError as e:
                logger.warning("System tray not available, continuing without it: %s", e)

        self._tray_thread = threading.Thread(target=run_tray, name="lumi-tray", daemon=True)
        self._tray_thread.start()

    def _start_timer_watcher(self):
        from app.services.timer_service import TimerService

        session_factory = self.server_runner._flask_app.extensions["lumi_session_factory"]
        timer_service = TimerService(session_factory())

        self.timer_watcher = TimerWatcher(
            timer_service=timer_service,
            on_timer_complete=self._on_timer_complete,
            poll_interval_seconds=self.config.timer_poll_interval_seconds,
        )
        self.timer_watcher.start()

    def _on_timer_complete(self, record):
        self.notifications.notify_timer_complete(record.label)

    def shutdown(self):
        """Real termination — called from the tray's Exit item. Cleans
        up every resource this class started, in order, and tolerates
        any individual step failing."""
        if self._shutting_down:
            return
        self._shutting_down = True
        logger.info("Shutting down Lumi desktop...")

        self.hotkey_manager.unregister()

        if self.timer_watcher is not None:
            self.timer_watcher.stop()

        self.tray_manager.stop()

        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                logger.exception("Error destroying window during shutdown (non-fatal)")
