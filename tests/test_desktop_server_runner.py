import socket

import pytest

from desktop.server_runner import find_available_port, PortUnavailableError, ServerRunner, HOST


def test_find_available_port_returns_preferred_port_when_free():
    # Use a high, unusual port unlikely to be in use in any test environment.
    port = find_available_port(preferred_port=58231, max_attempts=5)
    assert port == 58231


def test_find_available_port_skips_occupied_port():
    """Real socket binding, not mocked — proves the conflict-detection
    actually works, not just that the code compiles."""
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind((HOST, 58241))
    blocker.listen(1)
    try:
        port = find_available_port(preferred_port=58241, max_attempts=5)
        assert port != 58241
        assert port in range(58241, 58241 + 5)
    finally:
        blocker.close()


def test_find_available_port_raises_when_nothing_free():
    blockers = []
    base = 58260
    try:
        for i in range(3):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((HOST, base + i))
            s.listen(1)
            blockers.append(s)

        with pytest.raises(PortUnavailableError):
            find_available_port(preferred_port=base, max_attempts=3)
    finally:
        for s in blockers:
            s.close()


def test_server_runner_base_url_before_start_raises():
    runner = ServerRunner(preferred_port=58270)
    with pytest.raises(RuntimeError):
        _ = runner.base_url


def test_server_runner_is_running_false_before_start():
    runner = ServerRunner(preferred_port=58271)
    assert runner.is_running() is False


def test_server_runner_starts_and_binds_localhost_only():
    runner = ServerRunner(preferred_port=58280)
    base_url = runner.start()

    assert base_url.startswith("http://127.0.0.1:")
    assert runner.is_running() is True
    assert runner.port is not None

    # Confirm it's actually reachable on localhost.
    import time
    import urllib.request

    for _ in range(20):
        try:
            with urllib.request.urlopen(base_url, timeout=1) as resp:
                assert resp.status == 200
                break
        except Exception:
            time.sleep(0.2)
    else:
        pytest.fail("Server did not become reachable on localhost within timeout")


def test_server_runner_never_binds_wildcard_address():
    """HOST is a module-level constant, not derived from any input —
    this test exists to make a future accidental change (e.g. reading
    host from config) fail loudly."""
    assert HOST == "127.0.0.1"
