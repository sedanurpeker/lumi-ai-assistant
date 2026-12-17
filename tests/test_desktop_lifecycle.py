from unittest.mock import MagicMock, patch

from desktop.app_lifecycle import AppLifecycle
from desktop.config import DesktopConfig


def make_lifecycle():
    config = DesktopConfig(port=58390)
    return AppLifecycle(config)


def test_shutdown_unregisters_hotkey():
    lifecycle = make_lifecycle()
    lifecycle.hotkey_manager.unregister = MagicMock()
    lifecycle.tray_manager.stop = MagicMock()
    lifecycle.shutdown()
    lifecycle.hotkey_manager.unregister.assert_called_once()


def test_shutdown_stops_timer_watcher_if_started():
    lifecycle = make_lifecycle()
    fake_watcher = MagicMock()
    lifecycle.timer_watcher = fake_watcher
    lifecycle.hotkey_manager.unregister = MagicMock()
    lifecycle.tray_manager.stop = MagicMock()

    lifecycle.shutdown()

    fake_watcher.stop.assert_called_once()


def test_shutdown_stops_tray():
    lifecycle = make_lifecycle()
    lifecycle.hotkey_manager.unregister = MagicMock()
    lifecycle.tray_manager.stop = MagicMock()

    lifecycle.shutdown()

    lifecycle.tray_manager.stop.assert_called_once()


def test_shutdown_destroys_window_if_created():
    lifecycle = make_lifecycle()
    lifecycle.hotkey_manager.unregister = MagicMock()
    lifecycle.tray_manager.stop = MagicMock()
    fake_window = MagicMock()
    lifecycle._window = fake_window

    lifecycle.shutdown()

    fake_window.destroy.assert_called_once()


def test_shutdown_is_idempotent():
    """Calling shutdown twice (e.g. tray Exit clicked twice, or window
    close racing with tray exit) must not double-run cleanup or raise."""
    lifecycle = make_lifecycle()
    lifecycle.hotkey_manager.unregister = MagicMock()
    lifecycle.tray_manager.stop = MagicMock()

    lifecycle.shutdown()
    lifecycle.shutdown()

    assert lifecycle.hotkey_manager.unregister.call_count == 1


def test_shutdown_tolerates_window_destroy_failure():
    lifecycle = make_lifecycle()
    lifecycle.hotkey_manager.unregister = MagicMock()
    lifecycle.tray_manager.stop = MagicMock()
    fake_window = MagicMock()
    fake_window.destroy.side_effect = RuntimeError("simulated failure")
    lifecycle._window = fake_window

    lifecycle.shutdown()  # must not raise


def test_window_closing_hides_instead_of_destroying():
    """The core 'close -> hide to tray' behavior — verified by calling
    the actual closing handler and checking it returns False (pywebview's
    signal to cancel the close) and calls hide(), not destroy()."""
    lifecycle = make_lifecycle()
    fake_window = MagicMock()
    lifecycle._window = fake_window

    result = lifecycle._on_window_closing()

    fake_window.hide.assert_called_once()
    fake_window.destroy.assert_not_called()
    assert result is False


def test_window_closing_allows_real_close_during_shutdown():
    lifecycle = make_lifecycle()
    fake_window = MagicMock()
    lifecycle._window = fake_window
    lifecycle._shutting_down = True

    result = lifecycle._on_window_closing()

    assert result is True


def test_tray_open_shows_window():
    lifecycle = make_lifecycle()
    fake_window = MagicMock()
    lifecycle._window = fake_window

    lifecycle._show_window()

    fake_window.show.assert_called_once()


def test_tray_chat_shows_window_and_navigates():
    lifecycle = make_lifecycle()
    fake_window = MagicMock()
    lifecycle._window = fake_window

    lifecycle._show_chat()

    fake_window.show.assert_called_once()
    fake_window.evaluate_js.assert_called_once()
    assert "chat" in fake_window.evaluate_js.call_args[0][0]


def test_navigate_tolerates_evaluate_js_failure():
    lifecycle = make_lifecycle()
    fake_window = MagicMock()
    fake_window.evaluate_js.side_effect = RuntimeError("simulated failure")
    lifecycle._window = fake_window

    lifecycle._navigate("settings")  # must not raise


def test_hotkey_trigger_shows_window_and_focuses_chat():
    lifecycle = make_lifecycle()
    fake_window = MagicMock()
    lifecycle._window = fake_window

    lifecycle._on_hotkey()

    fake_window.show.assert_called_once()
    fake_window.evaluate_js.assert_called_once()
    assert "focusChat" in fake_window.evaluate_js.call_args[0][0]


def test_hotkey_trigger_before_window_created_is_safe():
    lifecycle = make_lifecycle()
    lifecycle._window = None
    lifecycle._on_hotkey()  # must not raise
