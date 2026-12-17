"""
ConversationService: stores conversation turns. This is deliberately
separate from MemoryService — a message being said is not the same as a
fact being remembered (requirement 8). MemoryExtractor is what decides
whether something in a message is worth promoting to long-term memory;
ConversationService just stores what was said, unconditionally.
"""

from __future__ import annotations

from datetime import datetime
from typing import List

from app.memory.working_memory import ConversationTurn
from app.models.db_models import ConversationModel, MessageModel

DEFAULT_USER_ID = "local"
VALID_ROLES = {"user", "lumi"}


class ConversationService:
    def __init__(self, session):
        self.session = session

    def get_or_create_active_conversation(self, user_id: str = DEFAULT_USER_ID) -> ConversationModel:
        """One ongoing conversation per user for now — this is a single-user
        local companion, not a multi-thread chat app. A "start new
        conversation" control can call start_new_conversation() explicitly
        later (e.g. Phase 7's chat UI) without changing this default."""
        conversation = (
            self.session.query(ConversationModel)
            .filter_by(user_id=user_id)
            .order_by(ConversationModel.updated_at.desc())
            .first()
        )
        if conversation is None:
            conversation = self.start_new_conversation(user_id)
        return conversation

    def start_new_conversation(self, user_id: str = DEFAULT_USER_ID) -> ConversationModel:
        conversation = ConversationModel(user_id=user_id)
        self.session.add(conversation)
        self.session.commit()
        return conversation

    def add_message(self, conversation_id: int, role: str, content: str) -> MessageModel:
        if role not in VALID_ROLES:
            raise ValueError(f"Unknown role '{role}'. Valid roles: {sorted(VALID_ROLES)}")
        if not content or not content.strip():
            raise ValueError("Message content cannot be empty.")

        message = MessageModel(conversation_id=conversation_id, role=role, content=content.strip())
        self.session.add(message)

        conversation = self.session.get(ConversationModel, conversation_id)
        if conversation is not None:
            conversation.updated_at = datetime.now()

        self.session.commit()
        return message

    def get_recent_messages(self, conversation_id: int, limit: int = 20) -> List[ConversationTurn]:
        rows = (
            self.session.query(MessageModel)
            .filter_by(conversation_id=conversation_id)
            .order_by(MessageModel.created_at.desc())
            .limit(limit)
            .all()
        )
        rows.reverse()  # chronological order
        return [ConversationTurn(role=r.role, content=r.content, timestamp=r.created_at) for r in rows]

    def delete_all_conversations(self, user_id: str = DEFAULT_USER_ID) -> int:
        """The conversation half of "Forget Everything" (see
        app/services/account_service.py). Deletes every conversation for
        this user; MessageModel rows cascade via the FK relationship
        (see ConversationModel.messages, cascade="all, delete-orphan").
        Returns the number of conversations removed."""
        conversations = self.session.query(ConversationModel).filter_by(user_id=user_id).all()
        count = len(conversations)
        for conversation in conversations:
            self.session.delete(conversation)
        self.session.commit()
        return count
