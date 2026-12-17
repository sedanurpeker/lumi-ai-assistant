"""
Persistence models.

LumiStateModel is a single-row table for now — this is a personal,
single-user companion (see spec section 20/24: don't over-engineer).
A `user_id` column is included so multi-user support can be added later
without a schema rewrite; it is unused today.

InteractionLog exists so Phase 4 (memory system) has real interaction
history to build "important events" retrieval on top of, instead of
having to backfill it later.

MemoryModel / ConversationModel / MessageModel were added in Phase 2.5.
See app/memory/models.py for why long-term memory is one table with a
`memory_type` column rather than four separate tables, and why
conversation history is intentionally a separate concept from memory.
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import Column, Integer, Float, String, DateTime, Text, ForeignKey, Boolean
from sqlalchemy.orm import relationship

from app.database.db import Base


class LumiStateModel(Base):
    __tablename__ = "lumi_state"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, default="local", nullable=False)

    happiness = Column(Float, default=80.0, nullable=False)
    energy = Column(Float, default=75.0, nullable=False)
    hunger = Column(Float, default=30.0, nullable=False)
    social_need = Column(Float, default=20.0, nullable=False)
    stress = Column(Float, default=10.0, nullable=False)

    relationship_score = Column(Integer, default=0, nullable=False)

    transient_mood = Column(String, nullable=True)
    transient_mood_expires_at = Column(DateTime, nullable=True)

    last_update = Column(DateTime, default=datetime.now, nullable=False)


class InteractionLog(Base):
    __tablename__ = "interaction_log"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, default="local", nullable=False)
    action = Column(String, nullable=False)
    timestamp = Column(DateTime, default=datetime.now, nullable=False)


class MemoryModel(Base):
    __tablename__ = "memory"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, default="local", nullable=False, index=True)

    memory_type = Column(String, nullable=False, index=True)
    content = Column(Text, nullable=False)

    importance = Column(Float, default=0.5, nullable=False)
    confidence = Column(Float, default=1.0, nullable=False)

    created_at = Column(DateTime, default=datetime.now, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, nullable=False)
    last_accessed_at = Column(DateTime, nullable=True)
    access_count = Column(Integer, default=0, nullable=False)

    source = Column(String, default="manual", nullable=False)
    # Stored as a JSON string rather than a JSON column type — SQLite's JSON
    # support is limited and this keeps the model portable to Postgres later
    # (json.dumps/loads either way; a real JSON column can replace this
    # column type later without touching any code that reads/writes it via
    # the metadata_dict property below).
    metadata_json = Column(Text, default="{}", nullable=False)

    is_archived = Column(Boolean, default=False, nullable=False, index=True)

    # Phase 7: optional semantic embedding, stored as a JSON-encoded list
    # of floats — not a native vector type. Simple SQLite-compatible
    # representation is the right call at this project's scale (per the
    # spec's own "no vector database yet" instruction); nullable because
    # not every memory has one (no embedding provider configured, or the
    # provider call failed at creation time — see MemoryService._attach_embedding).
    embedding_json = Column(Text, nullable=True)
    embedding_provider = Column(String, nullable=True)

    @property
    def metadata_dict(self) -> dict:
        try:
            return json.loads(self.metadata_json or "{}")
        except (TypeError, ValueError):
            return {}

    @metadata_dict.setter
    def metadata_dict(self, value: dict) -> None:
        self.metadata_json = json.dumps(value or {})


class ConversationModel(Base):
    __tablename__ = "conversation"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, default="local", nullable=False, index=True)
    started_at = Column(DateTime, default=datetime.now, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, nullable=False)

    messages = relationship(
        "MessageModel", back_populates="conversation", cascade="all, delete-orphan"
    )


class MessageModel(Base):
    __tablename__ = "message"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversation.id"), nullable=False, index=True)
    role = Column(String, nullable=False)  # "user" | "lumi"
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False, index=True)

    conversation = relationship("ConversationModel", back_populates="messages")


class TimerModel(Base):
    """Backing store for TimerTool (Phase 6). A timer's `status` is
    computed lazily on read (see TimerService) rather than updated by a
    background scheduler — same lazy-tick pattern LumiStateModel already
    uses for emotion decay, so no new "always-running process" concept
    is introduced for one small feature."""

    __tablename__ = "timer"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, default="local", nullable=False, index=True)
    label = Column(String, nullable=True)
    duration_seconds = Column(Integer, nullable=False)
    started_at = Column(DateTime, default=datetime.now, nullable=False)
    completes_at = Column(DateTime, nullable=False)
    status = Column(String, default="running", nullable=False)  # "running" | "completed" | "cancelled"


class PermissionRequestModel(Base):
    """Backing store for the permission system (Phase 9). `token` is a
    securely random, unguessable string (see
    app.permissions.store.generate_token) — the ONLY thing the frontend
    ever sees or sends back to approve/deny. `arguments_json` is a frozen
    snapshot taken at request-creation time; approval always executes
    exactly this stored data, never anything the frontend sends at
    approval time, which is what makes "approve request X" structurally
    unable to execute a different tool or different arguments."""

    __tablename__ = "permission_request"

    id = Column(Integer, primary_key=True)
    token = Column(String, nullable=False, unique=True, index=True)
    user_id = Column(String, default="local", nullable=False, index=True)
    tool_name = Column(String, nullable=False)
    arguments_json = Column(Text, nullable=False)
    risk_level = Column(String, nullable=False)
    summary = Column(String, nullable=False)
    details_json = Column(Text, default="{}", nullable=False)
    status = Column(String, default="pending", nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    expires_at = Column(DateTime, nullable=False)
