"""
PermissionManager: decides, for a validated tool call, whether to allow
immediate execution or require the user's explicit confirmation first —
and is the only place that turns an approved token back into an actual
tool execution.

Security properties, enforced in code:
- A permission request is created from ALREADY-VALIDATED arguments (the
  caller validates via ToolRegistry.validate() before calling
  create_request) and stored as a frozen snapshot. Approval never accepts
  a tool name or arguments from the caller — only the token — so there is
  no way to approve request A's token and have request B's action run.
- Tokens are single-use: approve() and deny() both go through
  PermissionStore's atomic "only act on a still-pending row" check, so a
  replayed/reused token is rejected, not silently re-executed.
- Expired tokens are rejected before any execution is attempted.
"""

from __future__ import annotations

from typing import Optional

from app.permissions import policy
from app.permissions.models import (
    PermissionRequest,
    PermissionNotFoundError,
    PermissionExpiredError,
    PermissionAlreadyResolvedError,
)
from app.permissions.store import PermissionStore
from app.tools.models import RiskLevel, ToolResult
from app.tools.registry import ToolRegistry


class PermissionManager:
    def __init__(self, store: PermissionStore, tool_registry: ToolRegistry):
        self.store = store
        self.tool_registry = tool_registry

    def requires_confirmation(self, risk_level: RiskLevel) -> bool:
        return policy.requires_confirmation(risk_level)

    def create_request(
        self,
        tool_name: str,
        validated_arguments: dict,
        risk_level: RiskLevel,
        summary: str,
        details: Optional[dict] = None,
        user_id: str = "local",
    ) -> PermissionRequest:
        """`validated_arguments` must already have passed
        ToolRegistry.validate() — this method does not re-validate, it
        only stores and issues a token. Keeping validation the caller's
        responsibility avoids two separate validation code paths
        silently drifting apart."""
        return self.store.create(
            tool_name=tool_name,
            arguments=validated_arguments,
            risk_level=risk_level,
            summary=summary,
            details=details,
            user_id=user_id,
        )

    def approve(self, token: str, user_id: str = "local") -> tuple:
        """Looks up the token, enforces the security invariants (exists,
        not expired, still pending), executes the EXACT stored tool
        call via ToolRegistry (never anything derived from the current
        request), marks the token consumed, and returns
        (PermissionRequest, ToolResult) — the request is returned too
        because the caller (the orchestrator) needs tool_name to
        generate a natural-language summary of what just happened.
        Raises PermissionNotFoundError / PermissionExpiredError /
        PermissionAlreadyResolvedError — callers catch these and respond
        accordingly, never let them propagate as a raw 500."""
        request = self.store.get_by_token(token, user_id=user_id)
        if request is None:
            raise PermissionNotFoundError("No permission request found for this token.")

        if request.status == "expired" or request.is_expired():
            raise PermissionExpiredError("This permission request has expired.")

        if request.status != "pending":
            raise PermissionAlreadyResolvedError(
                f"This permission request was already {request.status}."
            )

        # Mark consumed BEFORE executing — if execution somehow raises,
        # the token is still burned, matching the one-time-use guarantee.
        consumed = self.store.mark_consumed(token, user_id=user_id)
        if not consumed:
            raise PermissionAlreadyResolvedError("This permission request was already resolved.")

        result = self.tool_registry.validate_and_execute(request.tool_name, request.arguments)
        return request, result

    def deny(self, token: str, user_id: str = "local") -> PermissionRequest:
        request = self.store.get_by_token(token, user_id=user_id)
        if request is None:
            raise PermissionNotFoundError("No permission request found for this token.")

        if request.status == "expired" or request.is_expired():
            raise PermissionExpiredError("This permission request has expired.")

        if request.status != "pending":
            raise PermissionAlreadyResolvedError(
                f"This permission request was already {request.status}."
            )

        self.store.mark_denied(token, user_id=user_id)
        request.status = "denied"
        return request
