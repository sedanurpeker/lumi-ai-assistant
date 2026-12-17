"""
NotificationManager wraps plyer's cross-platform notification API (Toast
notifications on Windows). Every call is guarded — a missing
notification backend must never crash Lumi. Used only for meaningful
assistant events (timer completion) — never spammed, never fired for
synthetic/demo purposes.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("lumi.desktop.notifications")


class NotificationManager:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled

    def notify(self, title: str, message: str) -> bool:
        """Returns True if the notification was (probably) shown, False
        if it was skipped or failed — never raises."""
        if not self.enabled:
            return False

        try:
            from plyer import notification
        except Exception:
            logger.warning("Notification backend unavailable; skipping notification: %s", title)
            return False

        try:
            notification.notify(title=title, message=message, app_name="Lumi", timeout=8)
            return True
        except Exception:
            logger.exception("Failed to show notification (non-fatal): %s", title)
            return False

    def notify_timer_complete(self, label: Optional[str] = None) -> bool:
        message = f"Your {label} is finished." if label else "Your timer is finished."
        return self.notify("🌙 Lumi", message)
