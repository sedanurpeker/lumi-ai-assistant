"""Time-of-day awareness. Kept isolated so future context signals
(app focus, calendar, etc.) can be added here without touching the engine.
"""

from __future__ import annotations

from datetime import datetime


def get_time_period(now: datetime) -> str:
    hour = now.hour
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 23:
        return "evening"
    return "night"
