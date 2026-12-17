"""
TimerWatcher: a thin, low-frequency polling loop that OBSERVES the
existing TimerService for completions and fires a desktop notification.
It never creates, modifies, or duplicates timer state — TimerService
remains the single source of truth. This module only asks "did anything
I was watching finish?" and reacts.

Detection strategy: track which timer ids were "running" on the last
poll. If an id drops out of that set on a later poll, look it up
directly (TimerService.get_timer) to see whether it finished or was
cancelled — only notify for the former.
"""

from __future__ import annotations

import logging
import threading
from typing import Set

from app.services.timer_service import TimerService

logger = logging.getLogger("lumi.desktop.timer_watcher")


class TimerWatcher:
    def __init__(self, timer_service: TimerService, on_timer_complete, poll_interval_seconds: int = 5):
        self.timer_service = timer_service
        self.on_timer_complete = on_timer_complete
        self.poll_interval_seconds = poll_interval_seconds
        self._last_seen_ids: Set[int] = set()
        self._stop_event = threading.Event()
        self._thread = None

    def poll_once(self) -> None:
        """One observation cycle — exposed separately from start() so
        tests can drive it deterministically without a real background
        thread or real sleeps."""
        try:
            active = self.timer_service.list_active_timers()
        except Exception:
            logger.exception("Failed to query active timers (non-fatal, will retry next poll)")
            return

        current_ids = {t.id for t in active}
        dropped_ids = self._last_seen_ids - current_ids

        for timer_id in dropped_ids:
            try:
                record = self.timer_service.get_timer(timer_id)
            except Exception:
                logger.exception("Failed to look up timer %s after it dropped out of the active list", timer_id)
                continue

            if record is not None and record.status == "completed":
                try:
                    self.on_timer_complete(record)
                except Exception:
                    logger.exception("Notification callback failed for timer %s (non-fatal)", timer_id)

        self._last_seen_ids = current_ids

    def start(self) -> None:
        if self._thread is not None:
            return

        def loop():
            while not self._stop_event.is_set():
                self.poll_once()
                self._stop_event.wait(self.poll_interval_seconds)

        self._thread = threading.Thread(target=loop, name="lumi-timer-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
