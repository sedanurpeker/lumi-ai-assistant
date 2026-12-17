"""
MemoryService: the only place that knows about both the database and the
memory domain model, mirroring how LumiService bridges LumiEngine and the
DB. Routes and the extraction pipeline call this; nothing else touches
MemoryModel rows directly.

Phase 7 additions: optional embedding generation at creation time (via an
injected EmbeddingProvider — app/memory stays free of the dependency
itself, see app/ai/embeddings.py), preference/goal supersession, and a
secret-content guard. All additive — nothing about the Phase 2.5 CRUD
contract changed.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import List, Optional

from app.memory.models import MemoryRecord, MemoryType, validate_memory_input, InvalidMemoryError
from app.memory.relevance import RelevanceScorer, KeywordRelevanceScorer, rank_by_relevance
from app.memory.lifecycle import (
    find_duplicate,
    select_prune_candidates,
    find_supersession_candidate,
    SUPERSEDED_CONFIDENCE_FACTOR,
)
from app.memory.privacy import looks_like_secret
from app.models.db_models import MemoryModel

DEFAULT_USER_ID = "local"


def build_memory_service(session, embedding_provider=None) -> "MemoryService":
    """Convenience constructor used by Flask routes: wires in
    HybridRelevanceScorer (app/ai/relevance.py) when an embedding
    provider is configured, or plain KeywordRelevanceScorer otherwise.
    Deferred import keeps this file's top-level imports free of app.ai —
    callers that just want plain MemoryService(session) with no AI
    awareness at all can still do that directly."""
    if embedding_provider is not None:
        from app.ai.relevance import HybridRelevanceScorer

        return MemoryService(session, scorer=HybridRelevanceScorer(embedding_provider), embedding_provider=embedding_provider)
    return MemoryService(session)


def _to_record(row: MemoryModel) -> MemoryRecord:
    embedding = None
    if row.embedding_json:
        try:
            embedding = json.loads(row.embedding_json)
        except (TypeError, ValueError):
            embedding = None

    return MemoryRecord(
        id=row.id,
        user_id=row.user_id,
        memory_type=MemoryType(row.memory_type),
        content=row.content,
        importance=row.importance,
        confidence=row.confidence,
        created_at=row.created_at,
        updated_at=row.updated_at,
        last_accessed_at=row.last_accessed_at,
        access_count=row.access_count,
        source=row.source,
        metadata=row.metadata_dict,
        is_archived=row.is_archived,
        embedding=embedding,
        embedding_provider=row.embedding_provider,
    )


class MemoryService:
    def __init__(self, session, scorer: Optional[RelevanceScorer] = None, embedding_provider=None):
        self.session = session
        self.scorer = scorer or KeywordRelevanceScorer()
        # Optional — see app/ai/embeddings.py's module docstring for why
        # "not configured" is a valid, honest state rather than an error.
        self.embedding_provider = embedding_provider

    # ---------------------------------------------------------------- create

    def create_memory(
        self,
        content: str,
        memory_type: str,
        importance: float = 0.5,
        confidence: float = 1.0,
        source: str = "manual",
        metadata: Optional[dict] = None,
        user_id: str = DEFAULT_USER_ID,
        dedupe: bool = True,
        supersedes: bool = False,
    ) -> MemoryRecord:
        """Creates a memory, or — if dedupe is True and a near-duplicate
        already exists for this user+type — strengthens the existing one
        instead of creating a new one (requirement 9: bounded, non-spammy
        growth).

        If `supersedes` is True and memory_type is preference/goal, the
        most recently updated existing memory of the same type is marked
        as superseded by this new one — it stays fully intact and
        retrievable (never deleted or archived for this reason), just
        ranked lower by HybridRelevanceScorer going forward (see
        app/memory/lifecycle.py for why this isn't inferred from
        similarity alone). supersedes=True also SKIPS the dedup check
        below, even if dedupe=True — a changed preference is often
        textually very similar to the one it replaces ("prefer frontend"
        vs "prefer backend"), so running dedup first would wrongly
        reinforce the old value instead of creating the new one."""

        validate_memory_input(memory_type, content, importance, confidence, source)

        if looks_like_secret(content):
            raise InvalidMemoryError(
                "That looks like it might contain a password, API key, or other secret — "
                "Lumi won't remember it."
            )

        # A supersession candidate is explicitly signaling "this is a NEW,
        # different fact replacing an old one" — the dedup check must be
        # skipped for it, not just deprioritized. Textual similarity alone
        # can't tell "restated" from "changed" (this is the exact case
        # documented in app/memory/lifecycle.py's module docstring: "I
        # prefer frontend" and "I prefer backend" are ~90% textually
        # similar by difflib, well above the dedup threshold, despite
        # being opposite in meaning). Without this guard, dedup would
        # silently reinforce the OLD preference instead of creating the
        # new authoritative one — caught by
        # test_superseded_memories_handled_correctly_in_conversation.
        if dedupe and not supersedes:
            existing = self.list_memories(user_id=user_id, memory_type=memory_type, include_archived=False)
            duplicate = find_duplicate(content, existing)
            if duplicate is not None:
                return self._reinforce(duplicate, importance, confidence)

        row = MemoryModel(
            user_id=user_id,
            memory_type=memory_type,
            content=content.strip(),
            importance=importance,
            confidence=confidence,
            source=source,
        )
        row.metadata_dict = metadata or {}
        self._attach_embedding(row, content)

        self.session.add(row)
        self.session.commit()

        if supersedes:
            self._mark_supersession(memory_type, row.id, user_id)

        self._enforce_limits(user_id, memory_type)
        return _to_record(row)

    def _attach_embedding(self, row: MemoryModel, content: str) -> None:
        if self.embedding_provider is None:
            return
        from app.ai.embeddings import EmbeddingProviderError

        try:
            vector = self.embedding_provider.embed(content)
        except EmbeddingProviderError:
            return  # embedding is an enhancement, never a hard requirement to save a memory
        row.embedding_json = json.dumps(vector)
        row.embedding_provider = self.embedding_provider.name

    def _mark_supersession(self, memory_type: str, new_memory_id: int, user_id: str) -> None:
        existing = [
            m for m in self.list_memories(user_id=user_id, memory_type=memory_type, include_archived=False)
            if m.id != new_memory_id
        ]
        target = find_supersession_candidate(memory_type, existing)
        if target is None:
            return

        row = self._get_row(target.id, user_id)
        if row is None:
            return
        row.confidence = row.confidence * SUPERSEDED_CONFIDENCE_FACTOR
        metadata = row.metadata_dict
        metadata["superseded_by_id"] = new_memory_id
        row.metadata_dict = metadata
        self.session.commit()

    def _reinforce(self, existing: MemoryRecord, importance: float, confidence: float) -> MemoryRecord:
        """A duplicate statement is evidence the fact matters more, not a
        new fact — bump importance/confidence slightly and refresh recency,
        rather than creating memory spam."""
        row = self.session.get(MemoryModel, existing.id)
        row.importance = min(1.0, max(row.importance, importance))
        row.confidence = min(1.0, max(row.confidence, confidence))
        row.updated_at = datetime.now()
        self.session.commit()
        return _to_record(row)

    # ---------------------------------------------------------------- update

    def update_memory(
        self,
        memory_id: int,
        content: Optional[str] = None,
        importance: Optional[float] = None,
        user_id: str = DEFAULT_USER_ID,
    ) -> Optional[MemoryRecord]:
        row = self._get_row(memory_id, user_id)
        if row is None:
            return None

        new_content = content if content is not None else row.content
        new_importance = importance if importance is not None else row.importance
        validate_memory_input(row.memory_type, new_content, new_importance, row.confidence, row.source)

        if content is not None and looks_like_secret(new_content):
            raise InvalidMemoryError(
                "That looks like it might contain a password, API key, or other secret — "
                "Lumi won't remember it."
            )

        row.content = new_content.strip()
        row.importance = new_importance
        row.updated_at = datetime.now()
        if content is not None:
            self._attach_embedding(row, new_content)
        self.session.commit()
        return _to_record(row)

    def mark_accessed(self, memory_id: int, user_id: str = DEFAULT_USER_ID) -> Optional[MemoryRecord]:
        row = self._get_row(memory_id, user_id)
        if row is None:
            return None
        row.access_count += 1
        row.last_accessed_at = datetime.now()
        self.session.commit()
        return _to_record(row)

    # ---------------------------------------------------------------- read

    def get_memory(self, memory_id: int, user_id: str = DEFAULT_USER_ID) -> Optional[MemoryRecord]:
        row = self._get_row(memory_id, user_id)
        return _to_record(row) if row else None

    def list_memories(
        self,
        user_id: str = DEFAULT_USER_ID,
        memory_type: Optional[str] = None,
        include_archived: bool = False,
    ) -> List[MemoryRecord]:
        query = self.session.query(MemoryModel).filter_by(user_id=user_id)
        if memory_type is not None:
            query = query.filter_by(memory_type=memory_type)
        if not include_archived:
            query = query.filter_by(is_archived=False)
        rows = query.order_by(MemoryModel.updated_at.desc()).all()
        return [_to_record(r) for r in rows]

    def retrieve_relevant(
        self,
        query: str,
        user_id: str = DEFAULT_USER_ID,
        top_k: int = 5,
        min_score: float = 0.05,
        mark_accessed: bool = True,
        now: Optional[datetime] = None,
    ) -> List[MemoryRecord]:
        """The scorer is injected — KeywordRelevanceScorer by default,
        or a HybridRelevanceScorer (app/ai/relevance.py) combining
        semantic + keyword + importance + recency + access frequency
        when an embedding provider is configured. MemoryService and this
        method's signature don't change either way."""
        now = now or datetime.now()
        candidates = self.list_memories(user_id=user_id, include_archived=False)
        ranked = rank_by_relevance(candidates, query, self.scorer, now, top_k=top_k, min_score=min_score)

        if mark_accessed:
            for memory in ranked:
                self.mark_accessed(memory.id, user_id=user_id)

        return ranked

    def explain_memory(self, memory_id: int, user_id: str = DEFAULT_USER_ID) -> Optional[str]:
        """A human-readable, friendly answer to "why do you remember
        this?" — sourced from fields that already exist, nothing new to
        maintain. Never mentions database internals, memory IDs, or
        embedding dimensions."""
        record = self.get_memory(memory_id, user_id=user_id)
        if record is None:
            return None

        date_str = record.created_at.strftime("%B %d").replace(" 0", " ") if hasattr(record.created_at, "strftime") else "recently"

        if record.source == "manual":
            return f"You (or the app) added this directly on {date_str}."
        if record.source == "rule_extracted":
            return f"You told me this during a conversation on {date_str}."
        if record.source == "llm_extracted":
            confidence_note = "" if record.confidence >= 0.7 else " — I'm not fully certain about this one"
            return f"I picked up on this while we were talking on {date_str}{confidence_note}."
        return f"Noted on {date_str}."

    # ---------------------------------------------------------------- delete

    def delete_memory(self, memory_id: int, user_id: str = DEFAULT_USER_ID) -> bool:
        """Hard delete — this is the privacy-critical path. When a user asks
        Lumi to forget something, it must actually be gone, not archived."""
        row = self._get_row(memory_id, user_id)
        if row is None:
            return False
        self.session.delete(row)
        self.session.commit()
        return True

    def clear_all(self, user_id: str = DEFAULT_USER_ID) -> int:
        """Full wipe for one user — the "delete everything Lumi remembers
        about me" control. Returns the number of memories removed."""
        rows = self.session.query(MemoryModel).filter_by(user_id=user_id).all()
        count = len(rows)
        for row in rows:
            self.session.delete(row)
        self.session.commit()
        return count

    # ---------------------------------------------------------------- internal

    def _get_row(self, memory_id: int, user_id: str) -> Optional[MemoryModel]:
        return (
            self.session.query(MemoryModel)
            .filter_by(id=memory_id, user_id=user_id)
            .one_or_none()
        )

    def _enforce_limits(self, user_id: str, memory_type: str) -> None:
        active = self.list_memories(user_id=user_id, memory_type=memory_type, include_archived=False)
        to_archive = select_prune_candidates(active)
        if not to_archive:
            return

        ids = [m.id for m in to_archive]
        rows = self.session.query(MemoryModel).filter(MemoryModel.id.in_(ids)).all()
        for row in rows:
            row.is_archived = True
        self.session.commit()
