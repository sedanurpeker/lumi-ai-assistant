import sys
from unittest.mock import MagicMock, patch

import pytest

from desktop.hotkey import HotkeyManager, HotkeyUnavailableError


def test_register_success_with_mocked_keyboard_lib():
    mock_keyboard = MagicMock()
    manager = HotkeyManager("ctrl+shift+l", on_trigger=lambda: None)

    with patch.dict(sys.modules, {"keyboard": mock_keyboard}):
        manager.register()

    assert manager.is_registered is True
    mock_keyboard.add_hotkey.assert_called_once_with("ctrl+shift+l", manager.on_trigger)


def test_register_failure_raises_hotkey_unavailable_when_import_fails():
    """The real-world case: `keyboard` requires elevated permissions on
    some platforms (confirmed: Linux without root) and can fail even
    after successfully importing, or fail to import in restricted
    sandboxes — both must convert to the same clean, catchable error."""
    manager = HotkeyManager("ctrl+shift+l", on_trigger=lambda: None)

    with patch.dict(sys.modules, {"keyboard": None}):
        with pytest.raises(HotkeyUnavailableError):
            manager.register()

    assert manager.is_registered is False


def test_register_failure_raises_hotkey_unavailable_on_permission_error():
    mock_keyboard = MagicMock()
    mock_keyboard.add_hotkey.side_effect = PermissionError("requires root on this platform")
    manager = HotkeyManager("ctrl+shift+l", on_trigger=lambda: None)

    with patch.dict(sys.modules, {"keyboard": mock_keyboard}):
        with pytest.raises(HotkeyUnavailableError):
            manager.register()

    assert manager.is_registered is False


def test_unregister_calls_remove_hotkey_when_registered():
    mock_keyboard = MagicMock()
    manager = HotkeyManager("ctrl+shift+l", on_trigger=lambda: None)

    with patch.dict(sys.modules, {"keyboard": mock_keyboard}):
        manager.register()
        manager.unregister()

    mock_keyboard.remove_hotkey.assert_called_once_with("ctrl+shift+l")
    assert manager.is_registered is False


def test_unregister_is_safe_when_never_registered():
    manager = HotkeyManager("ctrl+shift+l", on_trigger=lambda: None)
    manager.unregister()  # must not raise, must not import keyboard at all
    assert manager.is_registered is False


def test_unregister_does_not_raise_if_removal_fails():
    mock_keyboard = MagicMock()
    manager = HotkeyManager("ctrl+shift+l", on_trigger=lambda: None)

    with patch.dict(sys.modules, {"keyboard": mock_keyboard}):
        manager.register()
        mock_keyboard.remove_hotkey.side_effect = RuntimeError("simulated failure")
        manager.unregister()  # must not raise

    assert manager.is_registered is False


def test_on_trigger_callback_is_invoked_when_hotkey_fires():
    triggered = []
    mock_keyboard = MagicMock()

    def fake_add_hotkey(combo, callback):
        callback()  # simulate the hotkey firing immediately

    mock_keyboard.add_hotkey.side_effect = fake_add_hotkey
    manager = HotkeyManager("ctrl+shift+l", on_trigger=lambda: triggered.append(True))

    with patch.dict(sys.modules, {"keyboard": mock_keyboard}):
        manager.register()

    assert triggered == [True]
