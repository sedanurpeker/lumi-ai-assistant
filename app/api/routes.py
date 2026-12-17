from __future__ import annotations

from flask import Blueprint, jsonify, current_app

from app.core.engine import ALLOWED_ACTIONS
from app.services.lumi_service import LumiService
from app.services.memory_service import MemoryService, build_memory_service
from app.services.conversation_service import ConversationService
from app.services.account_service import forget_everything

bp = Blueprint("api", __name__, url_prefix="/api")


def _session():
    return current_app.extensions["lumi_session_factory"]()


def _service() -> LumiService:
    return LumiService(_session(), tick_seconds=current_app.config["TICK_SECONDS"])


@bp.get("/lumi")
def get_lumi():
    return jsonify(_service().get_snapshot())


@bp.get("/lumi/tick")
def lumi_tick():
    return jsonify(_service().get_snapshot())


@bp.post("/lumi/action/<action>")
def lumi_action(action: str):
    if action not in ALLOWED_ACTIONS:
        return jsonify({"error": f"Unknown action '{action}'", "allowed": list(ALLOWED_ACTIONS)}), 400

    try:
        return jsonify(_service().perform_action(action))
    except Exception:
        current_app.logger.exception("Failed to perform action %s", action)
        return jsonify({"error": "Something went wrong applying that action."}), 500


@bp.post("/lumi/reset")
def lumi_reset():
    """Settings panel 'Reset Lumi' control. Resets Lumi's emotional state
    and relationship only — memories and conversation history are
    untouched. For the "delete everything" control, see
    /api/lumi/forget-everything."""
    try:
        return jsonify(_service().reset())
    except Exception:
        current_app.logger.exception("Failed to reset Lumi state")
        return jsonify({"error": "Something went wrong resetting Lumi."}), 500


@bp.post("/lumi/forget-everything")
def lumi_forget_everything():
    """Settings panel 'Forget Everything' control — genuinely deletes
    memories and conversation history in addition to resetting Lumi's
    emotional state. This is the fix for the "Reset Lumi didn't delete
    anything" bug: that button now does exactly what it always should
    have, and this is the separate, explicitly-more-destructive control."""
    session = _session()
    try:
        result = forget_everything(
            lumi_service=LumiService(session, tick_seconds=current_app.config["TICK_SECONDS"]),
            memory_service=build_memory_service(session, current_app.extensions.get("embedding_provider")),
            conversation_service=ConversationService(session),
        )
        return jsonify(
            {
                **result.lumi_snapshot,
                "memories_deleted": result.memories_deleted,
                "conversations_deleted": result.conversations_deleted,
            }
        )
    except Exception:
        current_app.logger.exception("Failed to forget everything")
        return jsonify({"error": "Something went wrong. Nothing may have been deleted."}), 500
