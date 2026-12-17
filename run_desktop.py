"""
Desktop entry point. `python run.py` still starts Lumi as a plain web
app (unmodified) — this is an ADDITIONAL way to launch the same
application, not a replacement.

    python run_desktop.py

For this phase, a Python-based launch is what's implemented and tested;
packaging an .exe is evaluated in the README but not claimed here unless
it were actually built and tested (it wasn't, in this environment).
"""

import logging
import sys

from desktop.app_lifecycle import AppLifecycle
from desktop.config import get_desktop_config
from desktop.server_runner import PortUnavailableError


def main():
    config = get_desktop_config()
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("lumi.desktop")

    lifecycle = AppLifecycle(config)
    try:
        lifecycle.start()
    except PortUnavailableError as e:
        logger.error("Could not start Lumi: %s", e)
        print(f"\nLumi couldn't start: {e}\nTry setting DESKTOP_PORT in .env to a different value.\n")
        sys.exit(1)
    except Exception:
        logger.exception("Lumi desktop failed to start")
        raise
    finally:
        lifecycle.shutdown()


if __name__ == "__main__":
    main()
