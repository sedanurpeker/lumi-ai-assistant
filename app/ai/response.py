"""
Every provider funnels its raw model output through this module before
anything downstream sees it. This is the enforcement point for requirement
15 (treat all model output as untrusted): unknown fields are dropped,
out-of-range values are dropped rather than trusted, and nothing here can
ever result in code execution, a shell command, or a direct database
write — a validated LumiAIResponse is just data.
"""

from __future__ import annotations

import json
import re
from typing import List, Optional

from app.ai.provider import LumiAIResponse
from app.core.engine import ALLOWED_ACTIONS
from app.memory.extraction import ExtractedMemoryCandidate
from app.memory.models import MemoryType, VALID_MEMORY_TYPES
from app.tools.models import ToolCallRequest

ALLOWED_EMOTIONAL_EXPRESSIONS = {"happy", "excited", "sleepy", "sad", "stressed", "lonely"}

_MAX_MESSAGE_CHARS = 2000
_MAX_MEMORY_CANDIDATES = 3
_MAX_CANDIDATE_CHARS = 500
_MAX_TOOL_ARGUMENTS = 10       # cap on number of argument fields, regardless of what the tool's own schema allows
_MAX_TOOL_ARG_STRING_CHARS = 2000
_TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")  # e.g. "browser.open_url"

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def strip_code_fences(text: str) -> str:
    return _CODE_FENCE_RE.sub("", text.strip()).strip()


def try_parse_json(text: str):
    """Returns the parsed value, or None if it isn't valid JSON. Never
    raises — a model that doesn't follow instructions is an expected
    failure mode, not a bug."""
    try:
        return json.loads(strip_code_fences(text))
    except (json.JSONDecodeError, TypeError):
        return None


def parse_llm_output_to_response(raw_text: str) -> LumiAIResponse:
    """
    Turns raw model output into a validated LumiAIResponse. If the model
    didn't return valid JSON, the entire raw text is used as the message
    (still capped/sanitized) rather than failing the whole turn — a
    conversational reply that ignored the JSON instruction is still a
    usable reply.
    """
    parsed = try_parse_json(raw_text)

    if isinstance(parsed, dict):
        return _build_response_from_dict(parsed)

    # Fall back to treating the raw text as a plain-text reply.
    fallback_message = raw_text.strip()
    if not fallback_message:
        from app.ai.provider import AIProviderError

        raise AIProviderError("Model returned an empty response")

    return _build_response_from_dict({"message": fallback_message})


def _build_response_from_dict(raw: dict) -> LumiAIResponse:
    tool_call = _sanitize_tool_call(raw.get("tool_call"))

    message = raw.get("message")
    if not isinstance(message, str):
        message = ""
    message = message.strip()[:_MAX_MESSAGE_CHARS]

    # A message is required UNLESS the model is requesting a tool this
    # turn — the system prompt explicitly allows a brief/empty message in
    # that case, since the real reply comes on the follow-up turn after
    # the tool result is known.
    if not message and tool_call is None:
        from app.ai.provider import AIProviderError

        raise AIProviderError("Model response had no usable message")

    emotional_expression = raw.get("emotional_expression")
    if emotional_expression not in ALLOWED_EMOTIONAL_EXPRESSIONS:
        emotional_expression = None

    suggested_action = raw.get("suggested_action")
    if suggested_action not in ALLOWED_ACTIONS:
        suggested_action = None

    memory_candidates = _sanitize_memory_candidates(raw.get("memory_candidates"))

    return LumiAIResponse(
        message=message,
        emotional_expression=emotional_expression,
        memory_candidates=memory_candidates,
        suggested_action=suggested_action,
        tool_call=tool_call,
    )


def _sanitize_tool_call(value) -> Optional[ToolCallRequest]:
    """Structural sanitization only — this does NOT know about any
    specific tool's schema (that's ToolRegistry's job, applied later by
    the orchestrator). This just makes sure a `tool_call` field can't be
    used to smuggle something structurally dangerous: an unbounded
    argument dict, deeply nested values, or a tool name that isn't even
    shaped like one of ours ("namespace.action")."""
    if not isinstance(value, dict):
        return None

    tool_name = value.get("tool")
    if not isinstance(tool_name, str) or not _TOOL_NAME_RE.match(tool_name):
        return None

    raw_arguments = value.get("arguments")
    if raw_arguments is None:
        raw_arguments = {}
    if not isinstance(raw_arguments, dict):
        return None
    if len(raw_arguments) > _MAX_TOOL_ARGUMENTS:
        return None

    arguments = {}
    for key, val in raw_arguments.items():
        if not isinstance(key, str):
            return None
        # Only JSON primitives, no nested objects/arrays — every real tool
        # schema in this phase only takes strings/integers/booleans, so
        # anything else is already outside what any tool could accept.
        if isinstance(val, str):
            arguments[key] = val[:_MAX_TOOL_ARG_STRING_CHARS]
        elif isinstance(val, bool):
            arguments[key] = val
        elif isinstance(val, int):
            arguments[key] = val
        elif val is None:
            continue
        else:
            return None

    return ToolCallRequest(tool=tool_name, arguments=arguments)


def _sanitize_memory_candidates(value) -> List[str]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, str) and item.strip():
            out.append(item.strip()[:_MAX_CANDIDATE_CHARS])
        if len(out) >= _MAX_MEMORY_CANDIDATES:
            break
    return out


def validate_extracted_candidates(raw_text: str) -> List[ExtractedMemoryCandidate]:
    """Used by LLM-backed extraction. Same philosophy as response
    validation: malformed or out-of-range entries are dropped individually
    rather than failing the whole extraction, since one bad item shouldn't
    discard the rest."""
    parsed = try_parse_json(raw_text)
    if not isinstance(parsed, list):
        return []

    candidates: List[ExtractedMemoryCandidate] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue

        memory_type = item.get("memory_type")
        content = item.get("content")
        if memory_type not in VALID_MEMORY_TYPES:
            continue
        if not isinstance(content, str) or not content.strip():
            continue

        importance = _clamp01(item.get("importance", 0.5))
        confidence = _clamp01(item.get("confidence", 0.7))
        supersedes = bool(item.get("supersedes", False))

        candidates.append(
            ExtractedMemoryCandidate(
                memory_type=MemoryType(memory_type),
                content=content.strip()[:_MAX_CANDIDATE_CHARS],
                importance=importance,
                confidence=confidence,
                source="llm_extracted",
                supersedes=supersedes,
            )
        )

    return candidates


def _clamp01(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.5
    return max(0.0, min(1.0, value))
