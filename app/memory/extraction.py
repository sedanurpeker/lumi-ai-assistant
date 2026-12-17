"""
Memory extraction: turning free text into candidate long-term memories.

No LLM call here on purpose — Phase 2.5 is about proving the architecture
with something deterministic and testable. `MemoryExtractor` is the seam:
Phase 5 adds an LLM-backed extractor that implements the same `extract()`
signature and returns the same `ExtractedMemoryCandidate` shape, so nothing
downstream (MemoryService, the API, tests) needs to change.

RuleBasedExtractor intentionally only recognizes a handful of explicit,
low-ambiguity patterns ("remember that...", "I like...", "my goal is...").
It will miss plenty of real statements — that's expected and fine. Its job
isn't to be smart, it's to prove memories flow end-to-end from a message to
storage to retrieval before an LLM's judgment gets involved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Protocol

from app.memory.models import MemoryType


@dataclass
class ExtractedMemoryCandidate:
    memory_type: MemoryType
    content: str
    importance: float
    confidence: float
    source: str
    supersedes: bool = False  # Phase 7: signals "this replaces an existing preference/goal", see app/memory/lifecycle.py


class MemoryExtractor(Protocol):
    def extract(self, text: str) -> List[ExtractedMemoryCandidate]:
        ...


class ManualExtractor:
    """Trivial passthrough for explicit, user-initiated memory creation
    (e.g. an "Add memory" form) — no pattern matching, the caller already
    knows exactly what should be remembered."""

    def extract(self, text: str) -> List[ExtractedMemoryCandidate]:
        return [
            ExtractedMemoryCandidate(
                memory_type=MemoryType.SEMANTIC,
                content=text.strip(),
                importance=0.6,
                confidence=1.0,
                source="manual",
            )
        ]


# (pattern, memory_type, importance) — order matters, first match wins per
# sentence so overlapping patterns don't create duplicate candidates.
_PATTERNS = [
    (re.compile(r"remember that (.+)", re.IGNORECASE), MemoryType.SEMANTIC, 0.75),
    (re.compile(r"remember (.+)", re.IGNORECASE), MemoryType.SEMANTIC, 0.7),
    (re.compile(r"my goal is (?:to )?(.+)", re.IGNORECASE), MemoryType.GOAL, 0.65),
    (re.compile(r"i want to (.+)", re.IGNORECASE), MemoryType.GOAL, 0.55),
    (re.compile(r"i(?:'m| am) (?:working on|building) (.+)", re.IGNORECASE), MemoryType.SEMANTIC, 0.6),
    (re.compile(r"i (?:prefer|would rather) (.+)", re.IGNORECASE), MemoryType.PREFERENCE, 0.55),
    (re.compile(r"i (?:like|love|enjoy) (.+)", re.IGNORECASE), MemoryType.PREFERENCE, 0.5),
    (re.compile(r"(?:today|yesterday)[,]? i (.+)", re.IGNORECASE), MemoryType.EPISODIC, 0.5),
]

# Explicit "this replaces something I said before" signals — matched
# FIRST (see extract()), and deliberately narrow: guessing supersession
# from similarity alone is unreliable (see lifecycle.py's module
# docstring), so this only fires on clear change-of-mind phrasing.
_SUPERSESSION_PATTERNS = [
    (re.compile(r"i(?:'ve| have) realized (?:that )?i (?:actually )?prefer (.+)", re.IGNORECASE), MemoryType.PREFERENCE, 0.7),
    (re.compile(r"i(?:'ve| have) changed my mind[,]? (?:i|now i) (?:prefer|want) (.+)", re.IGNORECASE), MemoryType.PREFERENCE, 0.7),
    (re.compile(r"i (?:used to prefer|no longer prefer) .*?(?:but|,) now i prefer (.+)", re.IGNORECASE), MemoryType.PREFERENCE, 0.7),
    (re.compile(r"my (?:new )?goal is now (?:to )?(.+)", re.IGNORECASE), MemoryType.GOAL, 0.7),
    (re.compile(r"i(?:'ve| have) decided (?:my goal is|to focus on) (.+)", re.IGNORECASE), MemoryType.GOAL, 0.65),
]

_MIN_FRAGMENT_LEN = 3  # ignore matches that are just noise ("i like." -> "")


def _split_sentences(text: str) -> List[str]:
    # Good enough for short chat-style input; not a real sentence tokenizer.
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p for p in parts if p]


class RuleBasedExtractor:
    def extract(self, text: str) -> List[ExtractedMemoryCandidate]:
        candidates: List[ExtractedMemoryCandidate] = []

        for sentence in _split_sentences(text):
            candidate = self._match_supersession(sentence)
            if candidate is None:
                candidate = self._match_ordinary(sentence)
            if candidate is not None:
                candidates.append(candidate)

        return candidates

    def _match_supersession(self, sentence: str) -> "ExtractedMemoryCandidate | None":
        for pattern, memory_type, importance in _SUPERSESSION_PATTERNS:
            match = pattern.search(sentence)
            if not match:
                continue
            fragment = match.group(1).strip().rstrip(".!?").strip()
            if len(fragment) < _MIN_FRAGMENT_LEN:
                continue
            return ExtractedMemoryCandidate(
                memory_type=memory_type,
                content=_compose_content(memory_type, fragment),
                importance=importance,
                confidence=0.75,
                source="rule_extracted",
                supersedes=True,
            )
        return None

    def _match_ordinary(self, sentence: str) -> "ExtractedMemoryCandidate | None":
        for pattern, memory_type, importance in _PATTERNS:
            match = pattern.search(sentence)
            if not match:
                continue

            fragment = match.group(1).strip().rstrip(".!?").strip()
            if len(fragment) < _MIN_FRAGMENT_LEN:
                continue

            return ExtractedMemoryCandidate(
                memory_type=memory_type,
                content=_compose_content(memory_type, fragment),
                importance=importance,
                confidence=0.8,  # rule-based, not certain the way a direct "remember" is
                source="rule_extracted",
            )
        return None


def _compose_content(memory_type: MemoryType, fragment: str) -> str:
    """Rewrites the matched fragment into a third-person memory statement,
    since it will later be read back as context, not as the user's own words."""
    if memory_type == MemoryType.GOAL:
        return f"The user's goal: {fragment}"
    if memory_type == MemoryType.PREFERENCE:
        return f"The user prefers/likes: {fragment}"
    if memory_type == MemoryType.EPISODIC:
        return f"The user mentioned: {fragment}"
    return f"The user said to remember: {fragment}"
