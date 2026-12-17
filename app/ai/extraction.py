"""
LLM-backed memory extraction, kept in app/ai rather than app/memory —
app/memory must stay AI-agnostic (it's the domain layer other clients,
including a future desktop client, will depend on without wanting an AI
dependency dragged in). Both classes here still satisfy the
MemoryExtractor protocol defined in app.memory.extraction, so nothing
that consumes a MemoryExtractor needs to know which kind it got.

RuleBasedExtractor is NOT replaced (requirement 9) — CombinedExtractor
runs it unconditionally and treats the LLM extractor as additive.
"""

from __future__ import annotations

from typing import List, Optional

from app.ai.provider import AIProvider, AIProviderError
from app.memory.extraction import ExtractedMemoryCandidate, RuleBasedExtractor
from app.memory.lifecycle import content_similarity, DUPLICATE_SIMILARITY_THRESHOLD


class LLMExtractor:
    """Adapter: delegates to an AIProvider's extract_memories(). This is
    what lets the same MemoryExtractor protocol cover both a regex-based
    implementation and an LLM-based one interchangeably."""

    def __init__(self, provider: AIProvider):
        self.provider = provider

    def extract(self, text: str) -> List[ExtractedMemoryCandidate]:
        return self.provider.extract_memories(text)


class CombinedExtractor:
    """
    Always runs RuleBasedExtractor (cheap, deterministic, no network
    dependency) and, if an LLM extractor is supplied, merges in its
    candidates too — skipping any that are near-duplicates of something
    the rule-based pass already caught, so the same fact doesn't get
    created twice just because both extractors noticed it.

    If the LLM extractor raises (provider down, bad key, etc.), extraction
    silently falls back to rule-based-only results rather than failing the
    whole conversation turn.
    """

    def __init__(self, rule_extractor: RuleBasedExtractor, llm_extractor: Optional[LLMExtractor] = None):
        self.rule_extractor = rule_extractor
        self.llm_extractor = llm_extractor

    def extract(self, text: str) -> List[ExtractedMemoryCandidate]:
        candidates = list(self.rule_extractor.extract(text))

        if self.llm_extractor is not None:
            try:
                llm_candidates = self.llm_extractor.extract(text)
            except AIProviderError:
                llm_candidates = []

            for candidate in llm_candidates:
                is_duplicate = any(
                    content_similarity(candidate.content, existing.content) >= DUPLICATE_SIMILARITY_THRESHOLD
                    for existing in candidates
                )
                if not is_duplicate:
                    candidates.append(candidate)

        return candidates
