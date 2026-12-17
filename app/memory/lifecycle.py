"""
Lifecycle rules: how memories get archived so storage doesn't grow
unbounded, and how near-duplicate memories get merged instead of piling up.

Archival is soft (is_archived=True, excluded from retrieval) — never a
silent hard delete. Hard deletion is a user-initiated privacy action only
(see MemoryService.delete_memory / clear_all), never an automatic one.
"""

from __future__ import annotations

from datetime import datetime
from difflib import SequenceMatcher
from typing import List, Optional

from app.memory.models import MemoryRecord

# Per (user, memory_type). Kept small and explicit rather than "unlimited" —
# a personal companion doesn't need thousands of active memories to be useful,
# and an unbounded list makes retrieval noisier, not better.
MAX_ACTIVE_MEMORIES_PER_TYPE = 200

# Two memories of the same type are considered duplicates above this
# similarity — used to update-in-place instead of creating memory spam.
DUPLICATE_SIMILARITY_THRESHOLD = 0.85


def content_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.strip().lower(), b.strip().lower()).ratio()


def find_duplicate(
    candidate_content: str, existing: List[MemoryRecord]
) -> Optional[MemoryRecord]:
    """Returns the most similar existing memory if it's likely the same fact,
    else None. `existing` should already be filtered to the same user + type."""

    best: Optional[MemoryRecord] = None
    best_score = 0.0

    for memory in existing:
        score = content_similarity(candidate_content, memory.content)
        if score > best_score:
            best_score = score
            best = memory

    if best is not None and best_score >= DUPLICATE_SIMILARITY_THRESHOLD:
        return best
    return None


def select_prune_candidates(
    active_memories: List[MemoryRecord],
    max_count: Optional[int] = None,
    now: Optional[datetime] = None,
) -> List[MemoryRecord]:
    """Given all active memories of one (user, type), returns the ones that
    should be archived to bring the count back under max_count — lowest
    retention_score first. Returns [] if already within budget.

    max_count defaults to the module-level MAX_ACTIVE_MEMORIES_PER_TYPE,
    read at call time (not bound as a default argument) so tests can
    monkeypatch it."""

    if max_count is None:
        max_count = MAX_ACTIVE_MEMORIES_PER_TYPE

    if len(active_memories) <= max_count:
        return []

    now = now or datetime.now()
    ranked = sorted(active_memories, key=lambda m: m.retention_score(now))
    overflow = len(active_memories) - max_count
    return ranked[:overflow]


# ---------------------------------------------------------------- supersession
# Preferences and goals can genuinely change ("I prefer frontend" ->
# later -> "I prefer backend"). Unlike deduplication (same fact, restated),
# supersession is "a DIFFERENT, newer fact of the same kind that replaces
# an older one." Deliberately scoped to memory_type in {preference, goal}
# — semantic/episodic facts don't have the same "current value" concept
# (a graduation date doesn't get superseded by a later statement the way
# a preference does).
#
# Detection here is deliberately conservative and explicit-signal-based,
# not a similarity-guessing heuristic: MemoryExtractor is responsible for
# flagging *which* extracted candidates look like a stated change (see
# RuleBasedExtractor's contradiction patterns), and this module only
# picks the best existing memory to mark as superseded once a candidate
# has already been flagged. Guessing purely from embedding/keyword
# similarity is unreliable here — "I prefer frontend" and "I prefer
# backend" are textually near-identical but semantically opposite, so
# similarity alone can't tell "restated" from "changed."
SUPERSEDABLE_TYPES = {"preference", "goal"}

# Confidence multiplier applied to a memory once it's marked as
# superseded — it stays fully visible and retrievable (never deleted or
# archived for this reason), just marked as less current.
SUPERSEDED_CONFIDENCE_FACTOR = 0.6


def find_supersession_candidate(
    memory_type: str, existing: List[MemoryRecord]
) -> Optional[MemoryRecord]:
    """Given a same-type set of active, not-already-superseded memories,
    returns the most recently updated one — the most likely "current
    value" a new statement of the same type would be replacing. Returns
    None if there's nothing to supersede yet, or if this memory_type
    doesn't support supersession at all."""
    if memory_type not in SUPERSEDABLE_TYPES:
        return None

    candidates = [m for m in existing if not m.metadata.get("superseded_by_id")]
    if not candidates:
        return None

    return max(candidates, key=lambda m: m.updated_at)
