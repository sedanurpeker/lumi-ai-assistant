"""
PermissionStore: the only place that knows about both the database and
the PermissionRequest concept — same role TimerService plays for timers.
PermissionManager (the policy layer) depends on this; nothing else
touches PermissionRequestModel directly.
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from typing import Optional

from app.models.db_models import PermissionRequestModel
from app.permissions.models import (
    PermissionRequest,
    STATUS_PENDING,
    STATUS_DENIED,
    STATUS_EXPIRED,
    STATUS_CONSUMED,
)
from app.tools.models import RiskLevel

DEFAULT_USER_ID = "local"
DEFAULT_EXPIRY_MINUTES = 5


def generate_token() -> str:
    """32 bytes of CSPRNG randomness, URL-safe. Not sequential, not
    guessable — this is the entire credential a person's browser holds
    for one pending permission, so it needs real entropy, not just
    'not the database primary key'."""
    return secrets.token_urlsafe(32)


def _to_domain(row: PermissionRequestModel) -> PermissionRequest:
    return PermissionRequest(
        id=row.id,
        token=row.token,
        tool_name=row.tool_name,
        arguments=json.loads(row.arguments_json),
        risk_level=RiskLevel(row.risk_level),
        summary=row.summary,
        details=json.loads(row.details_json or "{}"),
        user_id=row.user_id,
        status=row.status,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


class PermissionStore:
    def __init__(self, session, expiry_minutes: int = DEFAULT_EXPIRY_MINUTES):
        self.session = session
        self.expiry_minutes = expiry_minutes

    def create(
        self,
        tool_name: str,
        arguments: dict,
        risk_level: RiskLevel,
        summary: str,
        details: Optional[dict] = None,
        user_id: str = DEFAULT_USER_ID,
    ) -> PermissionRequest:
        now = datetime.now()
        row = PermissionRequestModel(
            token=generate_token(),
            user_id=user_id,
            tool_name=tool_name,
            arguments_json=json.dumps(arguments),
            risk_level=risk_level.value,
            summary=summary,
            details_json=json.dumps(details or {}),
            status=STATUS_PENDING,
            created_at=now,
            expires_at=now + timedelta(minutes=self.expiry_minutes),
        )
        self.session.add(row)
        self.session.commit()
        return _to_domain(row)

    def get_by_token(self, token: str, user_id: str = DEFAULT_USER_ID) -> Optional[PermissionRequest]:
        row = (
            self.session.query(PermissionRequestModel)
            .filter_by(token=token, user_id=user_id)
            .one_or_none()
        )
        if row is None:
            return None

        # Lazy expiry, same pattern TimerService uses for completion —
        # no background sweeper needed for a single-user local app.
        if row.status == STATUS_PENDING and datetime.now() >= row.expires_at:
            row.status = STATUS_EXPIRED
            self.session.commit()

        return _to_domain(row)

    def mark_consumed(self, token: str, user_id: str = DEFAULT_USER_ID) -> bool:
        row = self._pending_row(token, user_id)
        if row is None:
            return False
        row.status = STATUS_CONSUMED
        self.session.commit()
        return True

    def mark_denied(self, token: str, user_id: str = DEFAULT_USER_ID) -> bool:
        row = self._pending_row(token, user_id)
        if row is None:
            return False
        row.status = STATUS_DENIED
        self.session.commit()
        return True

    def _pending_row(self, token: str, user_id: str) -> Optional[PermissionRequestModel]:
        row = (
            self.session.query(PermissionRequestModel)
            .filter_by(token=token, user_id=user_id)
            .one_or_none()
        )
        if row is None:
            return None
        if row.status == STATUS_PENDING and datetime.now() >= row.expires_at:
            row.status = STATUS_EXPIRED
            self.session.commit()
            return None
        if row.status != STATUS_PENDING:
            return None
        return row
