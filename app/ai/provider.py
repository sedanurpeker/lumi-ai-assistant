"""
AIProvider: the interface every AI backend implements. Lumi's core
(LumiEngine, MemoryService, ConversationService) never imports this module
or anything under app/ai/providers — dependency direction only goes
one way: AI subsystem depends on the domain, never the reverse.

The LLM is never trusted as an authority. A provider's job is to produce a
LumiAIResponse; whether any of it becomes a persisted memory or a reply the
user sees is decided by ConversationOrchestrator, after validation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Protocol

from app.memory.extraction import ExtractedMemoryCandidate
from app.tools.models import ToolCallRequest


class AIProviderError(Exception):
    """Raised when a provider can't produce a usable result — network
    failure, bad status code, missing credentials, or output that can't be
    salvaged even as plain text. Callers (ConversationOrchestrator) catch
    this and fall back to a deterministic provider; they never need to
    inspect *why* it failed to stay functional."""


@dataclass
class LumiAIResponse:
    """
    Structured, validated output of a single AI turn.
    """

    message: str
    emotional_expression: Optional[str] = None   # AI's suggested mood word — advisory only, never overrides EmotionSystem
    memory_candidates: List[str] = field(default_factory=list)  # short factual statements, still go through MemoryService validation
    suggested_action: Optional[str] = None        # one of app.core.engine.ALLOWED_ACTIONS, or None — never auto-applied
    tool_call: Optional[ToolCallRequest] = None  # untrusted until ToolRegistry validates it


class AIProvider(Protocol):
    name: str

    def generate_response(self, context: "AIContext") -> LumiAIResponse:  # noqa: F821 (forward ref, see context.py)
        ...

    def extract_memories(self, text: str) -> List[ExtractedMemoryCandidate]:
        ...
