from __future__ import annotations

from flask import Blueprint, jsonify, request, current_app

from app.ai.context import VALID_LANGUAGES, DEFAULT_LANGUAGE
from app.permissions.manager import PermissionManager
from app.permissions.models import (
    PermissionNotFoundError,
    PermissionExpiredError,
    PermissionAlreadyResolvedError,
)
from app.permissions.store import PermissionStore
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService, build_memory_service
from app.services.lumi_service import LumiService
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.tools.factory import build_tool_registry

bp = Blueprint("conversation_api", __name__, url_prefix="/api/conversation")


def _session():
    return current_app.extensions["lumi_session_factory"]()


def _orchestrator() -> ConversationOrchestrator:
    session = _session()
    tool_registry = build_tool_registry(session)
    return ConversationOrchestrator(
        conversation_service=ConversationService(session),
        memory_service=build_memory_service(session, current_app.extensions.get("embedding_provider")),
        lumi_service=LumiService(session, tick_seconds=current_app.config["TICK_SECONDS"]),
        primary_provider=current_app.extensions["ai_primary_provider"],
        fallback_provider=current_app.extensions["ai_fallback_provider"],
        tool_registry=tool_registry,
        permission_manager=PermissionManager(PermissionStore(session), tool_registry),
        max_recent_messages=current_app.config["AI_MAX_RECENT_MESSAGES"],
        max_relevant_memories=current_app.config["AI_MAX_RELEVANT_MEMORIES"],
    )


def _result_to_json(result) -> dict:
    return {
        "stored_message_id": result.stored_user_message_id,
        "lumi_message_id": result.stored_lumi_message_id,
        "message": result.message,
        "mood": result.mood,
        "relationship_stage": result.relationship_stage,
        "relationship_score": result.relationship_score,
        "created_memories": [
            {"id": m.id, "memory_type": m.memory_type.value, "content": m.content}
            for m in result.created_memories
        ],
        "used_fallback": result.used_fallback,
        "provider": result.provider_name,
        "tool_activity": (
            {
                "tool": result.tool_activity.tool,
                "success": result.tool_activity.success,
                "summary": result.tool_activity.summary,
            }
            if result.tool_activity
            else None
        ),
        "permission_required": result.permission_required,
    }


@bp.post("/message")
def post_message():
    data = request.get_json(silent=True) or {}
    content = (data.get("content") or "").strip()
    if not content:
        return jsonify({"error": "content is required"}), 400

    language = data.get("language", DEFAULT_LANGUAGE)
    if language not in VALID_LANGUAGES:
        language = DEFAULT_LANGUAGE
    english_practice_mode = bool(data.get("english_practice_mode", False))

    try:
        result = _orchestrator().handle_message(
            content, language=language, english_practice_mode=english_practice_mode
        )
    except Exception:
        current_app.logger.exception("Failed to process message")
        return jsonify({"error": "Something went wrong processing that message."}), 500

    return jsonify(_result_to_json(result))


@bp.get("/recent")
def recent_messages():
    session = _session()
    conversation_service = ConversationService(session)
    conversation = conversation_service.get_or_create_active_conversation()
    limit = int(request.args.get("limit", 20))
    turns = conversation_service.get_recent_messages(conversation.id, limit=limit)
    return jsonify(
        [
            {
                "role": t.role,
                "content": t.content,
                "timestamp": t.timestamp.isoformat() if t.timestamp else None,
            }
            for t in turns
        ]
    )


@bp.post("/new")
def new_conversation():
    """Starts a fresh conversation thread. Prior history stays in the
    database (nothing is deleted) — this just means the next message
    won't carry the old thread's recent-messages context."""
    session = _session()
    conversation_service = ConversationService(session)
    conversation = conversation_service.start_new_conversation()
    return jsonify({"conversation_id": conversation.id})


@bp.post("/permission/<token>/approve")
def approve_permission(token: str):
    """The person clicked 'Allow' on a permission card. Executes the
    EXACT tool call that was validated and stored when the request was
    created — nothing about this request (arguments, tool name) can
    change what runs; only the token identifies which pending request
    to act on."""
    try:
        result = _orchestrator().approve_permission(token)
    except PermissionNotFoundError:
        return jsonify({"error": "That permission request wasn't found. It may have already been used."}), 404
    except PermissionExpiredError:
        return jsonify({"error": "That permission request has expired. Ask Lumi again if you'd still like this done."}), 410
    except PermissionAlreadyResolvedError:
        return jsonify({"error": "That permission request was already handled."}), 409
    except Exception:
        current_app.logger.exception("Failed to approve permission request")
        return jsonify({"error": "Something went wrong approving that."}), 500

    return jsonify(_result_to_json(result))


@bp.post("/permission/<token>/deny")
def deny_permission(token: str):
    """The person clicked 'Cancel'. Nothing executes; the token is
    marked resolved so it can never be approved afterward either."""
    try:
        result = _orchestrator().deny_permission(token)
    except PermissionNotFoundError:
        return jsonify({"error": "That permission request wasn't found. It may have already been used."}), 404
    except PermissionExpiredError:
        return jsonify({"error": "That permission request has already expired."}), 410
    except PermissionAlreadyResolvedError:
        return jsonify({"error": "That permission request was already handled."}), 409
    except Exception:
        current_app.logger.exception("Failed to deny permission request")
        return jsonify({"error": "Something went wrong."}), 500

    return jsonify(_result_to_json(result))
