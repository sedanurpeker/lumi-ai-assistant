"""
This module exists specifically to fix a real product bug: "Reset Lumi"
only ever reset her emotional/relationship state, but conversations and
memories were never deleted by anything — there was no control that
actually forgot them. This module defines the two operations explicitly
and separately, matching what each button in Settings is supposed to do:

  reset_lumi()      -> LumiService.reset() alone. Emotional/relationship state only.
  forget_everything() -> memories + conversations + emotional/relationship state, all of it.

Kept as a thin orchestration function rather than a class — it has no
state of its own, just coordinates three services that already exist.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.lumi_service import LumiService
from app.services.memory_service import MemoryService
from app.services.conversation_service import ConversationService


@dataclass
class ForgetEverythingResult:
    lumi_snapshot: dict
    memories_deleted: int
    conversations_deleted: int


def forget_everything(
    lumi_service: LumiService,
    memory_service: MemoryService,
    conversation_service: ConversationService,
) -> ForgetEverythingResult:
    """The account-level "Forget Everything" operation. Deletes memories
    and conversation history, and resets Lumi's emotional/relationship
    state — genuinely everything, matching what the confirmation dialog
    tells the person will happen. This is destructive and irreversible;
    the API route and UI are both responsible for requiring explicit
    confirmation before calling this."""
    memories_deleted = memory_service.clear_all()
    conversations_deleted = conversation_service.delete_all_conversations()
    lumi_snapshot = lumi_service.reset()

    return ForgetEverythingResult(
        lumi_snapshot=lumi_snapshot,
        memories_deleted=memories_deleted,
        conversations_deleted=conversations_deleted,
    )
