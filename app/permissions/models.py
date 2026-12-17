"""
Domain shapes for the permission system. No storage, no policy decisions
here — just the vocabulary PermissionManager, PermissionStore, and the
orchestrator agree on, mirroring how app/tools/models.py separates data
shapes from execution logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Optional

from app.tools.models import RiskLevel

STATUS_PENDING = "pending"
STATUS_DENIED = "denied"
STATUS_EXPIRED = "expired"
STATUS_CONSUMED = "consumed"   # terminal: executed, token can never be reused


@dataclass
class PermissionRequest:
    """A pending ask for the user's confirmation before a medium/high-risk
    tool runs. `token` is the only thing the frontend ever sees or sends
    back — never the tool name/arguments directly, which is what makes
    "approve request X" unable to accidentally execute a different action."""

    id: int
    token: str
    tool_name: str
    arguments: Dict[str, Any]
    risk_level: RiskLevel
    summary: str
    details: Dict[str, Any] = field(default_factory=dict)
    user_id: str = "local"
    status: str = STATUS_PENDING
    created_at: datetime = field(default_factory=datetime.now)
    expires_at: Optional[datetime] = None

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        now = now or datetime.now()
        return self.expires_at is not None and now >= self.expires_at

    def as_dict(self) -> dict:
        return {
            "token": self.token,
            "tool": self.tool_name,
            "risk": self.risk_level.value,
            "summary": self.summary,
            "details": self.details,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }


class PermissionError_(Exception):
    """Base class — not used directly. Named with a trailing underscore
    only to avoid shadowing the builtin PermissionError."""


class PermissionNotFoundError(PermissionError_):
    """Raised when a token doesn't correspond to any known request."""


class PermissionExpiredError(PermissionError_):
    """Raised when a token is presented after its expiry window."""


class PermissionAlreadyResolvedError(PermissionError_):
    """Raised when a token that was already denied/consumed is presented
    again — the one-time-use guarantee."""
