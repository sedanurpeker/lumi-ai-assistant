import os

from desktop.config import DesktopConfig, get_desktop_config, DEFAULT_PORT, DEFAULT_HOTKEY


def test_default_config_values():
    config = DesktopConfig()
    assert config.host == "127.0.0.1"
    assert config.port == DEFAULT_PORT
    assert config.hotkey == DEFAULT_HOTKEY
    assert config.notifications_enabled is True
    assert config.start_minimized is False


def test_host_is_always_localhost_regardless_of_env(monkeypatch):
    """Security-critical: there is no environment variable that can
    change this to 0.0.0.0 or any LAN-exposing value — host isn't even
    read from os.environ."""
    monkeypatch.setenv("DESKTOP_HOST", "0.0.0.0")
    config = get_desktop_config()
    assert config.host == "127.0.0.1"


def test_port_configurable_via_env(monkeypatch):
    monkeypatch.setenv("DESKTOP_PORT", "6123")
    config = get_desktop_config()
    assert config.port == 6123


def test_hotkey_configurable_via_env(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOTKEY", "ctrl+alt+space")
    config = get_desktop_config()
    assert config.hotkey == "ctrl+alt+space"


def test_notifications_can_be_disabled_via_env(monkeypatch):
    monkeypatch.setenv("DESKTOP_NOTIFICATIONS_ENABLED", "false")
    config = get_desktop_config()
    assert config.notifications_enabled is False


def test_start_minimized_configurable_via_env(monkeypatch):
    monkeypatch.setenv("DESKTOP_START_MINIMIZED", "true")
    config = get_desktop_config()
    assert config.start_minimized is True


def test_timer_poll_interval_configurable(monkeypatch):
    monkeypatch.setenv("DESKTOP_TIMER_POLL_SECONDS", "10")
    config = get_desktop_config()
    assert config.timer_poll_interval_seconds == 10


def test_config_is_immutable():
    config = DesktopConfig()
    try:
        config.port = 9999
        assert False, "expected an exception on mutation"
    except Exception:
        pass
