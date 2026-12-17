import sys
from unittest.mock import MagicMock, patch

from desktop.notifications import NotificationManager


def test_notify_disabled_returns_false_without_touching_plyer():
    manager = NotificationManager(enabled=False)
    result = manager.notify("Title", "Message")
    assert result is False


def test_notify_success_with_mocked_plyer():
    mock_plyer_notification = MagicMock()
    manager = NotificationManager(enabled=True)

    with patch.dict(sys.modules, {"plyer": MagicMock(notification=mock_plyer_notification)}):
        result = manager.notify("🌙 Lumi", "Your timer is finished.")

    assert result is True
    mock_plyer_notification.notify.assert_called_once()
    call_kwargs = mock_plyer_notification.notify.call_args.kwargs
    assert call_kwargs["title"] == "🌙 Lumi"
    assert call_kwargs["message"] == "Your timer is finished."
    assert call_kwargs["app_name"] == "Lumi"


def test_notify_returns_false_when_plyer_import_fails():
    manager = NotificationManager(enabled=True)
    with patch.dict(sys.modules, {"plyer": None}):
        result = manager.notify("Title", "Message")
    assert result is False


def test_notify_returns_false_when_plyer_call_raises():
    """The real-world case: plyer's Linux backend needs a notification
    daemon (e.g. libnotify) that may not be present — the failure must
    degrade to False, never propagate as an exception."""
    mock_notification = MagicMock()
    mock_notification.notify.side_effect = RuntimeError("no notification daemon available")
    manager = NotificationManager(enabled=True)

    with patch.dict(sys.modules, {"plyer": MagicMock(notification=mock_notification)}):
        result = manager.notify("Title", "Message")

    assert result is False


def test_notify_timer_complete_with_label():
    mock_notification = MagicMock()
    manager = NotificationManager(enabled=True)

    with patch.dict(sys.modules, {"plyer": MagicMock(notification=mock_notification)}):
        manager.notify_timer_complete(label="Focus session")

    message = mock_notification.notify.call_args.kwargs["message"]
    assert "Focus session" in message


def test_notify_timer_complete_without_label():
    mock_notification = MagicMock()
    manager = NotificationManager(enabled=True)

    with patch.dict(sys.modules, {"plyer": MagicMock(notification=mock_notification)}):
        manager.notify_timer_complete(label=None)

    message = mock_notification.notify.call_args.kwargs["message"]
    assert "your timer" in message.lower()
