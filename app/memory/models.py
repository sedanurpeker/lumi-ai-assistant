"""
Memory domain model.

Deliberately engine-independent: no Flask, no SQLAlchemy. This mirrors the
same separation LumiEngine already uses — the domain objects here are what
app/services/memory_service.py maps to/from database rows, and what a
future desktop client (or the Phase 5 AI layer) can import directly.

Why 4 memory types instead of the 7 in the original spec: working memory
and short-term conversation history are not long-term storage concerns —
working memory is a computed view (see working_memory.py) and conversation
history has its own table (see Conversation/Message) precisely because it
is NOT the same thing as long-term memory. "Important events" is not a
distinct type; it's what EPISODIC memories are. That leaves four kinds of
durable memory, which differ in content shape but not in lifecycle or
storage mechanics, so one table with a `memory_type` column covers all of
them without duplicating CRUD/relevance/pruning logic four times over.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Optional


class MemoryType(str, Enum):
    SEMANTIC = "semantic"      # durable facts: "the user is learning Spanish"
    EPISODIC = "episodic"      # things that happened: "the user finished a project on Aug 1"
    PREFERENCE = "preference"  # how the user likes things: "prefers short answers"
    GOAL = "goal"              # something the user is working toward


VALID_MEMORY_TYPES = {t.value for t in MemoryType}

# Sources tell us how much to trust a memory and how it was made. "manual"
# and "rule_extracted" exist today; "llm_extracted" is reserved for Phase 5
# so extraction.py's interface doesn't need to change when that lands.
VALID_SOURCES = {"manual", "rule_extracted", "llm_extracted"}


class InvalidMemoryError(ValueError):
    pass


@dataclass
class MemoryRecord:
    """Engine-side representation of one long-term memory."""

    id: Optional[int]
    user_id: str
    memory_type: MemoryType
    content: str

    importance: float = 0.5     # 0.0-1.0, how much this matters
    confidence: float = 1.0     # 0.0-1.0, how sure we are this is accurate

    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    last_accessed_at: Optional[datetime] = None
    access_count: int = 0

    source: str = "manual"
    metadata: dict = field(default_factory=dict)
    is_archived: bool = False

    # Phase 7 additions. `embedding` is opaque data to this dataclass —
    # app/memory has no idea how it was computed (see app/ai/embeddings.py
    # for that). Preference/goal supersession (app/memory/lifecycle.py)
    # is tracked as metadata["superseded_by_id"] rather than a new
    # dataclass field — it reuses the existing JSON metadata column
    # instead of a schema change, and the memory stays fully intact and
    # retrievable either way (never hard-deleted for this reason alone).
    embedding: Optional[List[float]] = None
    embedding_provider: Optional[str] = None

    def retention_score(self, now: Optional[datetime] = None) -> float:
        """
        Used for pruning decisions (lifecycle.py) — higher survives longer.
        Combines importance, how recently it was touched, and how often
        it's actually been retrieved. Deliberately simple and inspectable.
        """
        now = now or datetime.now()
        reference = self.last_accessed_at or self.updated_at
        age_days = max(0.0, (now - reference).total_seconds() / 86400)

        # Halve influence roughly every 30 days of not being touched.
        recency_factor = 0.5 ** (age_days / 30)
        access_bonus = min(0.2, self.access_count * 0.02)

        return (self.importance * 0.7) + (recency_factor * 0.3) + access_bonus


def validate_memory_input(
    memory_type: str,
    content: str,
    importance: float,
    confidence: float,
    source: str = "manual",
) -> None:
    """Raises InvalidMemoryError with a clear reason. Used by the service
    layer so the same validation applies whether a memory is created via
    the API, the extractor, or a test."""

    if memory_type not in VALID_MEMORY_TYPES:
        raise InvalidMemoryError(
            f"Unknown memory_type '{memory_type}'. Valid types: {sorted(VALID_MEMORY_TYPES)}"
        )

    if not content or not content.strip():
        raise InvalidMemoryError("Memory content cannot be empty.")

    if len(content) > 2000:
        raise InvalidMemoryError("Memory content is too long (max 2000 chars).")

    if not (0.0 <= importance <= 1.0):
        raise InvalidMemoryError(f"importance must be between 0.0 and 1.0, got {importance}")

    if not (0.0 <= confidence <= 1.0):
        raise InvalidMemoryError(f"confidence must be between 0.0 and 1.0, got {confidence}")

    if source not in VALID_SOURCES:
        raise InvalidMemoryError(f"Unknown source '{source}'. Valid sources: {sorted(VALID_SOURCES)}")
