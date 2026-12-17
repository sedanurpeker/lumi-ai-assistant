"""
FakeAIProvider: test double implementing the exact AIProvider interface a
real provider does, so tests exercise the same code paths (orchestration,
validation, fallback-on-error) without a network call. Configure its
canned outputs per test rather than relying on default behavior when a
test cares about specific values.
"""

from __future__ import annotations

from typing import List, Optional

from app.ai.context import AIContext
from app.ai.provider import AIProviderError, LumiAIResponse
from app.memory.extraction import ExtractedMemoryCandidate


class FakeAIProvider:
    name = "fake"

    def __init__(
        self,
        response: Optional[LumiAIResponse] = None,
        memory_candidates: Optional[List[ExtractedMemoryCandidate]] = None,
        raise_on_generate: bool = False,
        raise_on_extract: bool = False,
    ):
        self._response = response
        self._memory_candidates = memory_candidates or []
        self._raise_on_generate = raise_on_generate
        self._raise_on_extract = raise_on_extract
        self.generate_calls: List[AIContext] = []
        self.extract_calls: List[str] = []

    def generate_response(self, context: AIContext) -> LumiAIResponse:
        self.generate_calls.append(context)
        if self._raise_on_generate:
            raise AIProviderError("Simulated provider failure")
        if self._response is not None:
            return self._response
        return LumiAIResponse(message=f"(fake) mood={context.mood}")

    def extract_memories(self, text: str) -> List[ExtractedMemoryCandidate]:
        self.extract_calls.append(text)
        if self._raise_on_extract:
            raise AIProviderError("Simulated extraction failure")
        return list(self._memory_candidates)
