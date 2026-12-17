"""
ConversationOrchestrator runs the full pipeline for one user message:

    persist user message
        -> extract candidate memories (rule-based + optional LLM)
        -> validate + persist memories via MemoryService
        -> build AI context (recent conversation + relevant memories + state
           + available tool descriptions)
        -> generate response (primary provider, falling back on failure)
        -> validate response (done inside the provider call, see app/ai/response.py)
        -> if a tool_call is present:
               -> ToolRegistry validates the tool name and arguments
               -> LOW risk: executes immediately, a second AI call
                  produces the natural-language reply (Phase 6 behavior,
                  unchanged)
               -> MEDIUM/HIGH risk (Phase 9): NOT executed. A
                  PermissionRequest is created instead and returned to
                  the caller; nothing runs until the person approves it
                  via approve_permission() (a separate call, usually a
                  later HTTP request once they click "Allow")
        -> persist any response-time memory candidates via MemoryService
        -> apply the "talk" interaction (relationship/emotion nudge —
           conversation itself counts as an interaction)
        -> persist Lumi's reply
        -> return

This is the only place that ties AI generation to persistence AND the
only place that ever calls ToolRegistry.validate_and_execute (directly,
or via PermissionManager.approve, which is the only OTHER caller of it)
— the AI never gets a path to execute anything itself, and nothing
medium/high-risk ever executes without going through
approve_permission(), which itself only runs after PermissionManager
has verified the token. Flask routes call this and nothing else; it has
no Flask import.
"""

from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass, field
from typing import List, Optional

from app.ai.context import AIContextBuilder, DEFAULT_LANGUAGE
from app.ai.extraction import CombinedExtractor, LLMExtractor
from app.ai.provider import AIProvider, AIProviderError
from app.memory.extraction import RuleBasedExtractor
from app.memory.models import InvalidMemoryError, MemoryRecord
from app.permissions.manager import PermissionManager
from app.permissions.models import (
    PermissionRequest,
    PermissionNotFoundError,
    PermissionExpiredError,
    PermissionAlreadyResolvedError,
)
from app.services.conversation_service import ConversationService, DEFAULT_USER_ID
from app.services.memory_service import MemoryService
from app.tools.registry import ToolRegistry
from app.tools.models import ToolResult, UnknownToolError, ToolValidationError

logger = logging.getLogger("lumi.orchestrator")


_ROOT_ALIASES = {
    "downloads": "downloads", "download": "downloads", "indirilenler": "downloads", "indirilen": "downloads",
    "documents": "documents", "document": "documents", "belgeler": "documents", "belgelerim": "documents",
    "dokumanlar": "documents",
}


def _fold_folder_word(value: str) -> str:
    """Lowercase + strip Turkish diacritics so 'İndirilenler' == 'indirilenler'."""
    import unicodedata

    text = value.strip().replace("İ", "i").replace("I", "ı").lower().replace("ı", "i")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    for suffix in (" klasoru", " klasor", " folder"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return text.strip()


def _normalize_root_aliases(arguments):
    """Real-model finding: on Turkish Windows the Downloads folder is shown as
    'İndirilenler' and the model passed that as the root. Map well-known
    localized names onto the SAME two allow-listed keys. Anything else is left
    untouched and still rejected by the tool's enum validation, so this
    widens no access."""
    if not isinstance(arguments, dict):
        return arguments
    fixed = dict(arguments)
    for key in ("root", "destination_root"):
        value = fixed.get(key)
        if isinstance(value, str):
            fixed[key] = _ROOT_ALIASES.get(_fold_folder_word(value), value)
    return fixed


def _looks_turkish(text: str) -> bool:
    lowered = (text or "").lower()
    return any(ch in lowered for ch in "çğışöü") or any(
        w in lowered.split() for w in ("merhaba", "lütfen", "yap", "aç", "klasör", "dosya", "kur", "saat")
    )


def _tool_failure_message(context, tool_name: str = "") -> str:
    """Honest message when a requested tool call is rejected. The model's own
    message is deliberately NOT shown here: it was written assuming success
    ('Tamam, hemen değiştiriyorum!') and would claim an action that never ran."""
    language = getattr(context, "language", "auto")
    turkish = language == "tr" or (language == "auto" and _looks_turkish(getattr(context, "user_message", "")))
    is_file_tool = tool_name.startswith("file.")
    if turkish:
        base = "Üzgünüm, bunu yapamadım ve hiçbir şeyi değiştirmedim."
        if is_file_tool:
            return (
                base + " Dosya işlemlerinde sadece İndirilenler (Downloads) ve Belgeler (Documents) "
                "klasörlerinde çalışabiliyorum. Klasörü ve tam dosya adını bir kez daha yazar mısın?"
            )
        return base + " İstersen isteğini biraz farklı anlatarak tekrar dener misin?"
    base = "Sorry, I couldn't do that and nothing was changed."
    if is_file_tool:
        return (
            base + " For file actions I can only work in your Downloads and Documents folders. "
            "Could you tell me the folder and the exact file name again?"
        )
    return base + " Could you try rephrasing the request?"


def _log_provider_failure(provider, exc: Exception) -> None:
    """Make silent fallbacks visible: without this, a bad key/model/network
    problem just looks like Lumi giving dumb canned answers. The message is
    truncated; API keys are sent in headers and never appear in these errors."""
    logger.warning(
        "AI provider '%s' failed; answering with the deterministic fallback instead. Reason: %s",
        getattr(provider, "name", type(provider).__name__),
        str(exc)[:300],
    )


@dataclass
class ToolActivity:
    """A small, friendly record of what Lumi just did — shown in the UI
    as an activity chip, never as raw tool JSON."""

    tool: str
    success: bool
    summary: str  # e.g. "Opened github.com", "Started a 25-minute timer"


@dataclass
class OrchestratorResult:
    stored_user_message_id: int
    stored_lumi_message_id: int
    message: str
    mood: str
    relationship_stage: str
    relationship_score: int
    created_memories: List[MemoryRecord] = field(default_factory=list)
    used_fallback: bool = False
    provider_name: str = ""
    tool_activity: Optional[ToolActivity] = None
    permission_required: Optional[dict] = None  # PermissionRequest.as_dict() — see app/permissions/models.py


# Friendly, generic summaries — deliberately not tool-specific JSON dumps.
def _summarize_tool_result(tool_name: str, result: ToolResult) -> str:
    if not result.success:
        return f"tried to use {tool_name}, but it didn't work: {result.error}"

    if tool_name == "browser.open_url":
        return f"opened {result.data.get('url', 'the page')}"
    if tool_name == "timer.create":
        minutes = result.data.get("duration_minutes")
        label = result.data.get("label")
        return f"started a {minutes}-minute timer" + (f" for '{label}'" if label else "")
    if tool_name == "file.search":
        count = len(result.data.get("matches", []))
        return f"found {count} matching file{'s' if count != 1 else ''}"
    if tool_name == "application.open":
        return f"opened {result.data.get('display_name', 'the application')}"
    if tool_name == "file.open":
        return f"opened {result.data.get('name', 'the file')}"
    if tool_name == "file.move":
        return f"moved {result.data.get('name', 'the file')} to {result.data.get('to_root', 'the destination')}"
    if tool_name == "file.rename":
        return f"renamed {result.data.get('old_name', 'the file')} to {result.data.get('new_name', 'the new name')}"

    return f"used {tool_name} successfully"


# Friendly, pre-execution description of what a PENDING action would do
# — shown in the permission confirmation card, never raw arguments.
def _summarize_tool_request(tool_name: str, arguments: dict) -> tuple:
    """Returns (summary, details) — details is a small structured dict
    the frontend can render into the confirmation card without needing
    to parse the summary text."""
    if tool_name == "file.move":
        name = arguments.get("destination_name") or arguments.get("path", "this file")
        from_root = arguments.get("root", "")
        to_root = arguments.get("destination_root", "")
        return (
            f"Move {name} from {from_root} to {to_root}",
            {"file": name, "from": from_root, "to": to_root},
        )
    if tool_name == "file.rename":
        old = arguments.get("path", "this file")
        new = arguments.get("new_name", "")
        return (f"Rename {old} to {new}", {"from_name": old, "to_name": new})

    return (f"Use {tool_name}", {"arguments": arguments})


class ConversationOrchestrator:
    def __init__(
        self,
        conversation_service: ConversationService,
        memory_service: MemoryService,
        lumi_service,
        primary_provider: AIProvider,
        fallback_provider: AIProvider,
        tool_registry: Optional[ToolRegistry] = None,
        permission_manager: Optional[PermissionManager] = None,
        max_recent_messages: int = 6,
        max_relevant_memories: int = 4,
    ):
        self.conversation_service = conversation_service
        self.memory_service = memory_service
        self.lumi_service = lumi_service
        self.primary_provider = primary_provider
        self.fallback_provider = fallback_provider
        self.tool_registry = tool_registry
        self.permission_manager = permission_manager

        self.context_builder = AIContextBuilder(
            conversation_service,
            memory_service,
            lumi_service,
            max_recent_messages=max_recent_messages,
            max_relevant_memories=max_relevant_memories,
        )
        self.rule_extractor = RuleBasedExtractor()

        # LLM extraction only makes sense when a real provider is configured
        # — if primary IS the fallback (see app/ai/factory.py), there's no
        # LLM to call, so extraction stays rule-based only.
        self._llm_extraction_enabled = primary_provider is not fallback_provider

    def handle_message(
        self,
        content: str,
        user_id: str = DEFAULT_USER_ID,
        language: str = DEFAULT_LANGUAGE,
        english_practice_mode: bool = False,
    ) -> OrchestratorResult:
        conversation = self.conversation_service.get_or_create_active_conversation(user_id)
        user_message = self.conversation_service.add_message(conversation.id, "user", content)

        created_memories: List[MemoryRecord] = []
        for candidate in self._build_extractor().extract(content):
            try:
                memory = self.memory_service.create_memory(
                    content=candidate.content,
                    memory_type=candidate.memory_type.value,
                    importance=candidate.importance,
                    confidence=candidate.confidence,
                    source=candidate.source,
                    user_id=user_id,
                    supersedes=candidate.supersedes,
                )
                created_memories.append(memory)
            except InvalidMemoryError:
                continue

        tools_description = self.tool_registry.describe_for_prompt() if self.tool_registry else ""

        context = self.context_builder.build(
            content,
            user_id=user_id,
            language=language,
            english_practice_mode=english_practice_mode,
            available_tools_description=tools_description,
        )

        used_fallback = False
        provider = self.primary_provider
        try:
            ai_response = provider.generate_response(context)
        except AIProviderError as exc:
            _log_provider_failure(self.primary_provider, exc)
            provider = self.fallback_provider
            used_fallback = True
            ai_response = provider.generate_response(context)

        final_message = ai_response.message
        tool_activity: Optional[ToolActivity] = None
        permission_request: Optional[PermissionRequest] = None

        if ai_response.tool_call is not None and self.tool_registry is not None:
            final_message, tool_activity, permission_request = self._handle_tool_call(
                provider, context, ai_response.tool_call, fallback_message=ai_response.message, user_id=user_id
            )

        for candidate_text in ai_response.memory_candidates:
            try:
                memory = self.memory_service.create_memory(
                    content=candidate_text,
                    memory_type="semantic",
                    importance=0.5,
                    confidence=0.6,
                    source="llm_extracted",
                    user_id=user_id,
                )
                created_memories.append(memory)
            except InvalidMemoryError:
                continue

        lumi_message = self.conversation_service.add_message(conversation.id, "lumi", final_message)
        updated_snapshot = self.lumi_service.perform_action("talk")

        return OrchestratorResult(
            stored_user_message_id=user_message.id,
            stored_lumi_message_id=lumi_message.id,
            message=final_message,
            mood=updated_snapshot["mood"],
            relationship_stage=updated_snapshot["relationship_stage"],
            relationship_score=updated_snapshot["relationship_score"],
            created_memories=created_memories,
            used_fallback=used_fallback,
            provider_name=provider.name,
            tool_activity=tool_activity,
            permission_required=permission_request.as_dict() if permission_request else None,
        )

    def _handle_tool_call(self, provider, context, tool_call, fallback_message: str, user_id: str):
        """Validates the requested tool call, then either:
        - LOW risk: executes via ToolRegistry immediately (Phase 6
          behavior, unchanged) and generates a natural-language
          follow-up.
        - MEDIUM/HIGH risk (Phase 9): creates a PermissionRequest
          instead of executing anything, and returns a friendly
          "I'll need your OK" message — the tool call itself is NOT
          reachable again from here; only approve_permission() (a
          completely separate call, gated by PermissionManager) can run
          it, and only with the exact stored tool_name/arguments.
        Never lets a bad tool request break the conversation."""
        try:
            tool = self.tool_registry.get(tool_call.tool)
            validated_args = self.tool_registry.validate(
                tool_call.tool, _normalize_root_aliases(tool_call.arguments)
            )
        except UnknownToolError:
            logger.warning("Model requested unknown tool: %s", tool_call.tool)
            return _tool_failure_message(context, tool_call.tool), None, None
        except ToolValidationError as e:
            logger.warning("Tool call failed validation: %s", e)
            return _tool_failure_message(context, tool_call.tool), None, None

        if tool.risk_level.requires_confirmation:
            if self.permission_manager is None:
                logger.warning("Tool '%s' requires confirmation but no PermissionManager is configured.", tool_call.tool)
                return fallback_message or "Sorry, I can't do that yet.", None, None

            summary, details = _summarize_tool_request(tool_call.tool, validated_args)
            request = self.permission_manager.create_request(
                tool_name=tool_call.tool,
                validated_arguments=validated_args,
                risk_level=tool.risk_level,
                summary=summary,
                details=details,
                user_id=user_id,
            )
            message = fallback_message.strip() if fallback_message and fallback_message.strip() else "I'll need your OK before I do that."
            return message, None, request

        result = self.tool_registry.validate_and_execute(tool_call.tool, validated_args)
        message, activity = self._followup_after_execution(provider, context, tool_call.tool, result, fallback_message)
        return message, activity, None

    def _followup_after_execution(self, provider, context, tool_name: str, result: ToolResult, fallback_message: str):
        """Shared by the immediate-LOW-risk-execution path and
        approve_permission() — one place generates the friendly
        activity summary and the natural-language follow-up reply after
        ANY tool actually runs, regardless of which path led here."""
        summary = _summarize_tool_result(tool_name, result)
        activity = ToolActivity(tool=tool_name, success=result.success, summary=summary)

        followup_context = dataclasses.replace(
            context,
            tool_result_summary=summary,
            available_tools_description="",  # no chaining — single tool call per turn
        )

        try:
            followup_response = provider.generate_response(followup_context)
        except AIProviderError as exc:
            _log_provider_failure(self.primary_provider, exc)
            return summary.capitalize() + ".", activity

        if not followup_response.message.strip():
            return summary.capitalize() + ".", activity

        return followup_response.message, activity

    def approve_permission(self, token: str, user_id: str = DEFAULT_USER_ID) -> OrchestratorResult:
        """Called when the person clicks "Allow" on a permission card —
        a separate HTTP call, usually well after handle_message()
        returned. Executes the EXACT stored tool request via
        PermissionManager.approve() (which is the only thing that can
        turn a token into a real tool execution), then runs the same
        natural-language follow-up any tool execution gets, and persists
        the result as a normal Lumi message — so approving a permission
        looks and feels exactly like any other tool response in the
        chat, just delayed by however long the person took to click
        Allow."""
        if self.permission_manager is None:
            raise RuntimeError("No PermissionManager configured")

        request, result = self.permission_manager.approve(token, user_id=user_id)

        conversation = self.conversation_service.get_or_create_active_conversation(user_id)

        # A fresh context for the follow-up call — mood/relationship/time
        # may have moved on since the request was created. The synthetic
        # "user_message" here is never shown or persisted as a real user
        # turn; it only seeds memory-relevance retrieval for this call.
        context = self.context_builder.build(request.summary, user_id=user_id)

        message, activity = self._followup_after_execution(
            self.primary_provider, context, request.tool_name, result, fallback_message=""
        )

        lumi_message = self.conversation_service.add_message(conversation.id, "lumi", message)
        updated_snapshot = self.lumi_service.perform_action("talk")

        return OrchestratorResult(
            stored_user_message_id=-1,  # no new user message was created for an approval
            stored_lumi_message_id=lumi_message.id,
            message=message,
            mood=updated_snapshot["mood"],
            relationship_stage=updated_snapshot["relationship_stage"],
            relationship_score=updated_snapshot["relationship_score"],
            used_fallback=False,
            provider_name=self.primary_provider.name,
            tool_activity=activity,
        )

    def deny_permission(self, token: str, user_id: str = DEFAULT_USER_ID) -> OrchestratorResult:
        """Called when the person clicks "Cancel." Nothing executes —
        PermissionManager.deny() only flips the stored status so the
        token can never be approved later (see the one-time-use
        guarantee)."""
        if self.permission_manager is None:
            raise RuntimeError("No PermissionManager configured")

        request = self.permission_manager.deny(token, user_id=user_id)

        conversation = self.conversation_service.get_or_create_active_conversation(user_id)
        message = "Okay, I won't do that."
        lumi_message = self.conversation_service.add_message(conversation.id, "lumi", message)
        updated_snapshot = self.lumi_service.get_snapshot()

        return OrchestratorResult(
            stored_user_message_id=-1,
            stored_lumi_message_id=lumi_message.id,
            message=message,
            mood=updated_snapshot["mood"],
            relationship_stage=updated_snapshot["relationship_stage"],
            relationship_score=updated_snapshot["relationship_score"],
            used_fallback=False,
            provider_name=self.primary_provider.name,
        )

    def _build_extractor(self):
        if not self._llm_extraction_enabled:
            return self.rule_extractor
        return CombinedExtractor(self.rule_extractor, LLMExtractor(self.primary_provider))
