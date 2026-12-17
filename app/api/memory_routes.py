from __future__ import annotations

from flask import Blueprint, jsonify, request, current_app

from app.memory.models import InvalidMemoryError
from app.services.memory_service import MemoryService, build_memory_service

bp = Blueprint("memory_api", __name__, url_prefix="/api/memory")


def _service() -> MemoryService:
    session = current_app.extensions["lumi_session_factory"]()
    return build_memory_service(session, current_app.extensions.get("embedding_provider"))


def _record_to_dict(record) -> dict:
    return {
        "id": record.id,
        "memory_type": record.memory_type.value,
        "content": record.content,
        "importance": record.importance,
        "confidence": record.confidence,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "last_accessed_at": record.last_accessed_at.isoformat() if record.last_accessed_at else None,
        "access_count": record.access_count,
        "source": record.source,
        "metadata": record.metadata,
        "is_archived": record.is_archived,
        # Never expose the raw embedding vector or dimension count — just
        # whether one exists, so the UI can show "semantic search enabled"
        # style state without leaking implementation details.
        "has_embedding": record.embedding is not None,
        "superseded": bool(record.metadata.get("superseded_by_id")),
    }


@bp.get("")
def list_memories():
    memory_type = request.args.get("memory_type")
    include_archived = request.args.get("include_archived", "false").lower() == "true"
    records = _service().list_memories(memory_type=memory_type, include_archived=include_archived)
    return jsonify([_record_to_dict(r) for r in records])


@bp.get("/relevant")
def relevant_memories():
    query = request.args.get("query", "")
    if not query.strip():
        return jsonify({"error": "query parameter is required"}), 400
    top_k = int(request.args.get("top_k", 5))
    records = _service().retrieve_relevant(query, top_k=top_k, mark_accessed=False)
    return jsonify([_record_to_dict(r) for r in records])


@bp.post("")
def create_memory():
    data = request.get_json(silent=True) or {}
    try:
        record = _service().create_memory(
            content=data.get("content", ""),
            memory_type=data.get("memory_type", ""),
            importance=float(data.get("importance", 0.5)),
            confidence=float(data.get("confidence", 1.0)),
            source=data.get("source", "manual"),
            metadata=data.get("metadata"),
        )
        return jsonify(_record_to_dict(record)), 201
    except InvalidMemoryError as e:
        return jsonify({"error": str(e)}), 400


@bp.patch("/<int:memory_id>")
def update_memory(memory_id: int):
    data = request.get_json(silent=True) or {}
    try:
        record = _service().update_memory(
            memory_id,
            content=data.get("content"),
            importance=data.get("importance"),
        )
    except InvalidMemoryError as e:
        return jsonify({"error": str(e)}), 400

    if record is None:
        return jsonify({"error": "Memory not found"}), 404
    return jsonify(_record_to_dict(record))


@bp.delete("/<int:memory_id>")
def delete_memory(memory_id: int):
    deleted = _service().delete_memory(memory_id)
    if not deleted:
        return jsonify({"error": "Memory not found"}), 404
    return jsonify({"deleted": True})


@bp.delete("")
def clear_all_memories():
    count = _service().clear_all()
    return jsonify({"deleted_count": count})


@bp.get("/<int:memory_id>/explain")
def explain_memory(memory_id: int):
    """Friendly answer to "why do you remember this?" — see
    MemoryService.explain_memory for what it draws from (never database
    internals, memory IDs, or embedding details)."""
    explanation = _service().explain_memory(memory_id)
    if explanation is None:
        return jsonify({"error": "Memory not found"}), 404
    return jsonify({"explanation": explanation})
