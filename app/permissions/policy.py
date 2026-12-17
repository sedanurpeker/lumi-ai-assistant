"""
Centralizes "does this risk level need confirmation" as its own named
policy, rather than scattering that decision across tools or the
orchestrator. Today this is a thin wrapper around
RiskLevel.requires_confirmation (app/tools/models.py) — kept as its own
module/function anyway so future policy evolution (e.g. a user-configurable
allowlist of auto-approved tools, or always-deny for HIGH until a future
phase implements it properly) has one obvious place to live, per the
"do not hardcode permission decisions inside individual tools" requirement.
"""

from __future__ import annotations

from app.tools.models import RiskLevel


def requires_confirmation(risk_level: RiskLevel) -> bool:
    return risk_level.requires_confirmation
