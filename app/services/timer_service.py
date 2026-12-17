"""
TimerService: the only place that knows about both the database and the
Timer concept. TimerTool depends on this (constructor-injected, same
pattern LumiService/MemoryService/ConversationService already use) rather
than touching TimerModel directly — keeps app/tools free of SQLAlchemy
imports, matching how app/memory stays free of AI imports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

from app.models.db_models import TimerModel

DEFAULT_USER_ID = "local"


@dataclass
class TimerRecord:
    id: int
    label: Optional[str]
    duration_seconds: int
    started_at: datetime
    completes_at: datetime
    status: str
    remaining_seconds: int

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "duration_seconds": self.duration_seconds,
            "started_at": self.started_at.isoformat(),
            "completes_at": self.completes_at.isoformat(),
            "status": self.status,
            "remaining_seconds": self.remaining_seconds,
        }


class TimerService:
    def __init__(self, session):
        self.session = session

    def create_timer(
        self, duration_seconds: int, label: Optional[str] = None, user_id: str = DEFAULT_USER_ID
    ) -> TimerRecord:
        now = datetime.now()
        row = TimerModel(
            user_id=user_id,
            label=label,
            duration_seconds=duration_seconds,
            started_at=now,
            completes_at=now.fromtimestamp(now.timestamp() + duration_seconds),
            status="running",
        )
        self.session.add(row)
        self.session.commit()
        return self._to_record(row, now)

    def list_active_timers(self, user_id: str = DEFAULT_USER_ID) -> List[TimerRecord]:
        now = datetime.now()
        rows = (
            self.session.query(TimerModel)
            .filter_by(user_id=user_id, status="running")
            .order_by(TimerModel.completes_at.asc())
            .all()
        )

        active = []
        for row in rows:
            if now >= row.completes_at:
                row.status = "completed"
                continue
            active.append(self._to_record(row, now))

        self.session.commit()  # persist any lazy completions from this read
        return active

    def cancel_timer(self, timer_id: int, user_id: str = DEFAULT_USER_ID) -> bool:
        row = (
            self.session.query(TimerModel)
            .filter_by(id=timer_id, user_id=user_id, status="running")
            .one_or_none()
        )
        if row is None:
            return False
        row.status = "cancelled"
        self.session.commit()
        return True

    def get_timer(self, timer_id: int, user_id: str = DEFAULT_USER_ID) -> Optional[TimerRecord]:
        """Single-row lookup by id, regardless of status. Added for
        Phase 8's desktop TimerWatcher, which needs to distinguish
        "this timer completed" from "this timer was cancelled" after
        noticing it dropped out of list_active_timers() — a read-only
        accessor, not new timer logic. TimerService remains the only
        source of truth; the desktop layer only ever observes it."""
        now = datetime.now()
        row = self.session.query(TimerModel).filter_by(id=timer_id, user_id=user_id).one_or_none()
        if row is None:
            return None
        if row.status == "running" and now >= row.completes_at:
            row.status = "completed"
            self.session.commit()
        return self._to_record(row, now)

    def _to_record(self, row: TimerModel, now: datetime) -> TimerRecord:
        remaining = max(0, int((row.completes_at - now).total_seconds()))
        return TimerRecord(
            id=row.id,
            label=row.label,
            duration_seconds=row.duration_seconds,
            started_at=row.started_at,
            completes_at=row.completes_at,
            status=row.status,
            remaining_seconds=remaining,
        )
