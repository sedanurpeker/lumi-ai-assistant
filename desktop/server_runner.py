"""
ServerRunner: starts the EXISTING Flask app (via app.create_app(), the
same factory run.py uses) in a background thread, bound to 127.0.0.1
only. This is the entire "backend startup strategy" — no second backend,
no duplicated routes, no reimplemented business logic. The desktop shell
is a second consumer of the same app.create_app() output the web version
uses.

Security: host is hardcoded to "127.0.0.1", never read from config or
environment, so there is no way to accidentally expose Lumi to the LAN
via a misconfigured .env value.
"""

from __future__ import annotations

import logging
import socket
import threading
from typing import Optional

logger = logging.getLogger("lumi.desktop.server")

HOST = "127.0.0.1"  # hardcoded, not configurable — see module docstring


class PortUnavailableError(Exception):
    """Raised when no usable port could be found after retrying — a
    clear, actionable error rather than a silent hang or crash."""


def find_available_port(preferred_port: int, max_attempts: int = 20) -> int:
    """Tries the preferred port first (keeps URLs predictable across
    runs), then scans forward. Each candidate is verified by actually
    binding a throwaway socket to it — the only reliable way to know a
    port is free, rather than guessing."""
    for offset in range(max_attempts):
        candidate = preferred_port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((HOST, candidate))
                return candidate
            except OSError:
                continue
    raise PortUnavailableError(
        f"Could not find a free port near {preferred_port} after {max_attempts} attempts."
    )


class ServerRunner:
    def __init__(self, preferred_port: int):
        self.preferred_port = preferred_port
        self.port: Optional[int] = None
        self._thread: Optional[threading.Thread] = None
        self._flask_app = None

    @property
    def base_url(self) -> str:
        if self.port is None:
            raise RuntimeError("ServerRunner has not started yet")
        return f"http://{HOST}:{self.port}/"

    def start(self) -> str:
        """Finds a free port, starts Flask in a daemon thread, and
        returns the base URL. Raises PortUnavailableError with a clear
        message rather than hanging if nothing is free."""
        from app import create_app  # deferred import: desktop/ must not be required to import app/ eagerly at package load

        self.port = find_available_port(self.preferred_port)
        self._flask_app = create_app()

        def run():
            # use_reloader=False is required here — the reloader forks a
            # second process and does not play well inside a thread.
            # threaded=True lets the UI make a couple of concurrent
            # requests without blocking; SQLAlchemy's scoped_session
            # (app/database/db.py) is already thread-local-scoped, so
            # this is safe without further changes.
            self._flask_app.run(host=HOST, port=self.port, debug=False, use_reloader=False, threaded=True)

        self._thread = threading.Thread(target=run, name="lumi-flask-server", daemon=True)
        self._thread.start()
        logger.info("Lumi server started on %s (localhost only)", self.base_url)
        return self.base_url

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()
