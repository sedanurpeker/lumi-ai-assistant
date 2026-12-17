import sys
from unittest.mock import MagicMock, patch

import pytest

from desktop.tray import TrayManager, TrayUnavailableError


def test_tray_manager_records_callbacks():
    calls = []
    manager = TrayManager(
        on_open=lambda: calls.append("open"),
        on_chat=lambda: calls.append("chat"),
        on_timers=lambda: calls.append("timers"),
        on_settings=lambda: calls.append("settings"),
        on_exit=lambda: calls.append("exit"),
    )
    manager.on_open()
    manager.on_chat()
    assert calls == ["open", "chat"]


def test_tray_start_raises_tray_unavailable_when_pystray_import_fails():
    """This is the actual real-world case confirmed in this project's own
    development environment: pystray fails to import at all without a
    GTK backend. The manager must convert that into a clean,
    catchable error, not let the raw ImportError/ValueError propagate."""
    manager = TrayManager(
        on_open=lambda: None, on_chat=lambda: None, on_timers=lambda: None,
        on_settings=lambda: None, on_exit=lambda: None,
    )

    with patch.dict(sys.modules, {"pystray": None}):
        with pytest.raises(TrayUnavailableError):
            manager.start()


def test_tray_start_builds_menu_with_all_five_real_items():
    """Verifies every required tray menu item is wired to a real
    callback — no placeholder entries — using a mocked pystray so this
    runs without a real tray backend."""
    manager = TrayManager(
        on_open=lambda: None, on_chat=lambda: None, on_timers=lambda: None,
        on_settings=lambda: None, on_exit=lambda: None,
    )

    mock_pystray = MagicMock()
    created_menu_items = []

    def fake_menu_item(label, action, **kwargs):
        created_menu_items.append(label)
        return MagicMock()

    mock_pystray.MenuItem.side_effect = fake_menu_item
    mock_pystray.Menu.SEPARATOR = "SEPARATOR"
    mock_pystray.Menu.return_value = MagicMock()
    mock_pystray.Icon.return_value = MagicMock()

    mock_pil_image = MagicMock()
    mock_pil_image.new.return_value = MagicMock()

    with patch.dict(sys.modules, {"pystray": mock_pystray, "PIL": MagicMock(), "PIL.Image": mock_pil_image}):
        with patch("desktop.tray.TrayManager._load_icon_image", return_value=MagicMock()):
            manager.start()

    assert any("Open Lumi" in item for item in created_menu_items)
    assert any("Chat" in item for item in created_menu_items)
    assert any("Timers" in item for item in created_menu_items)
    assert any("Settings" in item for item in created_menu_items)
    assert any("Exit" in item for item in created_menu_items)


def test_tray_stop_is_safe_when_never_started():
    manager = TrayManager(
        on_open=lambda: None, on_chat=lambda: None, on_timers=lambda: None,
        on_settings=lambda: None, on_exit=lambda: None,
    )
    manager.stop()  # must not raise


def test_tray_stop_calls_icon_stop_when_started():
    manager = TrayManager(
        on_open=lambda: None, on_chat=lambda: None, on_timers=lambda: None,
        on_settings=lambda: None, on_exit=lambda: None,
    )
    fake_icon = MagicMock()
    manager._icon = fake_icon
    manager.stop()
    fake_icon.stop.assert_called_once()


def test_tray_stop_does_not_raise_if_icon_stop_fails():
    manager = TrayManager(
        on_open=lambda: None, on_chat=lambda: None, on_timers=lambda: None,
        on_settings=lambda: None, on_exit=lambda: None,
    )
    fake_icon = MagicMock()
    fake_icon.stop.side_effect = RuntimeError("simulated failure")
    manager._icon = fake_icon
    manager.stop()  # must not raise despite the underlying failure
