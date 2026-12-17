"""
Wires conversation storage, deterministic extraction, and memory creation
together for one incoming user message. This is the seam Phase 5 will
extend: an LLM-backed extractor plugs into the same `extractor` parameter,
and an LLM-generated reply would get stored via the same
`conversation_service.add_message(role="lumi", ...)` call — nothing here
is AI-specific, it's just the pipeline shape AI will run through.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from app.memory.extraction import MemoryExtractor, RuleBasedExtractor
from app.memory.working_memory import WorkingMemory
from app.memory.models import MemoryRecord
from app.services.conversation_service import ConversationService, DEFAULT_USER_ID
from app.services.memory_service import MemoryService


@dataclass
class MessageResult:
    stored_message_id: int
    created_memories: List[MemoryRecord] = field(default_factory=list)
    working_memory: Optional[WorkingMemory] = None


def process_user_message(
    conversation_service: ConversationService,
    memory_service: MemoryService,
    content: str,
    user_id: str = DEFAULT_USER_ID,
    extractor: Optional[MemoryExtractor] = None,
) -> MessageResult:
    extractor = extractor or RuleBasedExtractor()

    conversation = conversation_service.get_or_create_active_conversation(user_id)
    message = conversation_service.add_message(conversation.id, role="user", content=content)

    created: List[MemoryRecord] = []
    for candidate in extractor.extract(content):
        memory = memory_service.create_memory(
            content=candidate.content,
            memory_type=candidate.memory_type.value,
            importance=candidate.importance,
            confidence=candidate.confidence,
            source=candidate.source,
            user_id=user_id,
        )
        created.append(memory)

    recent = conversation_service.get_recent_messages(conversation.id, limit=10)
    relevant = memory_service.retrieve_relevant(content, user_id=user_id, top_k=5)

    working_memory = WorkingMemory(recent_messages=recent, relevant_memories=relevant)

    return MessageResult(
        stored_message_id=message.id,
        created_memories=created,
        working_memory=working_memory,
    )
