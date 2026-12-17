"""
Read/cancel endpoints for timers created via TimerTool. There's no
"create timer" HTTP endpoint exposed directly on purpose — timers are
created through the conversation pipeline (the AI decides to call
timer.create), not by the frontend calling a timer API directly. This
keeps "Tool Decision" genuinely going through the AI, per the Phase 6
architecture, rather than the UI bypassing it for one convenient case.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, current_app

from app.services.timer_service import TimerService

bp = Blueprint("timer_api", __name__, url_prefix="/api/timers")


def _service() -> TimerService:
    session = current_app.extensions["lumi_session_factory"]()
    return TimerService(session)


@bp.get("")
def list_timers():
    timers = _service().list_active_timers()
    return jsonify([t.as_dict() for t in timers])


@bp.post("/<int:timer_id>/cancel")
def cancel_timer(timer_id: int):
    cancelled = _service().cancel_timer(timer_id)
    if not cancelled:
        return jsonify({"error": "Timer not found or already finished."}), 404
    return jsonify({"cancelled": True})
