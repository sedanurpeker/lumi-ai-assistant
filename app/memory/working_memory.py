"""
Working memory is deliberately NOT a stored table (see app/memory/models.py
docstring for why). It's a snapshot assembled on demand from:
  - the last few conversation messages (short-term)
  - the long-term memories most relevant to the current message

This is the shape the AI layer consumes as prompt context (see
app/ai/context.py, app/ai/prompt.py). Phase 7 adds grouping helpers so
the prompt can present clearly separated sections (goals vs preferences
vs other facts) instead of one flat list — presentation logic only, no
new storage.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

from app.memory.models import MemoryRecord, MemoryType


@dataclass
class ConversationTurn:
    role: str  # "user" | "lumi"
    content: str
    timestamp: Optional[datetime] = None  # added Phase 4 for chat UI display; optional, doesn't affect Phase 3 callers


@dataclass
class WorkingMemory:
    recent_messages: List[ConversationTurn]
    relevant_memories: List[MemoryRecord]

    def goals(self) -> List[MemoryRecord]:
        return [m for m in self.relevant_memories if m.memory_type == MemoryType.GOAL]

    def preferences(self) -> List[MemoryRecord]:
        return [m for m in self.relevant_memories if m.memory_type == MemoryType.PREFERENCE]

    def other_memories(self) -> List[MemoryRecord]:
        """Semantic facts and episodic events — everything that isn't a
        goal or preference, which get their own sections."""
        return [
            m for m in self.relevant_memories
            if m.memory_type not in (MemoryType.GOAL, MemoryType.PREFERENCE)
        ]

    def as_dict(self) -> dict:
        return {
            "recent_messages": [
                {"role": t.role, "content": t.content} for t in self.recent_messages
            ],
            "relevant_memories": [
                {
                    "id": m.id,
                    "memory_type": m.memory_type.value,
                    "content": m.content,
                    "importance": m.importance,
                }
                for m in self.relevant_memories
            ],
        }
