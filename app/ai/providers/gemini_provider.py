"""
Real AI provider backed by Google's Gemini API. Uses urllib from the
standard library, exactly like AnthropicProvider — a single JSON-in/
JSON-out POST, not enough surface area to justify the official google-
genai SDK dependency for this project (see README's Phase 10 section for
the full A-vs-B comparison this decision was based on).

Architecture decision, important to understand before reading further:
this provider does NOT use Gemini's native function-calling feature
(the `tools`/`functionDeclarations` request fields, or the
`functionCall` response field). Instead, it reuses the exact same
prompted-JSON-in-plain-text protocol AnthropicProvider already uses —
the system prompt (app/ai/prompt.py, shared unchanged) instructs the
model to respond with a JSON object matching LumiAIResponse's shape,
including a "tool_call" field, and app/ai/response.py's existing
parse_llm_output_to_response() parses it exactly as it would Anthropic's
output. This was a deliberate choice, not a limitation worked around:
using two structurally different tool-calling mechanisms (Anthropic's
prompted-JSON vs Gemini's native function-calling) would mean two
different response-shape-to-LumiAIResponse translation paths, which is
exactly the kind of "Gemini-specific JSON structures leaking downstream"
this phase's own requirements say to avoid. One shared protocol, two
providers that both speak it, stays truer to "the rest of Lumi must not
need to know which provider generated the response" than the
alternative would.

Only constructed by app.ai.factory when AI_PROVIDER=gemini and
GEMINI_API_KEY is present. Never imported by anything outside app/ai.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import List

from app.ai.context import AIContext
from app.ai.prompt import build_extraction_prompt, build_system_prompt, build_user_prompt
from app.ai.provider import AIProviderError, LumiAIResponse
from app.ai.response import parse_llm_output_to_response, validate_extracted_candidates
from app.memory.extraction import ExtractedMemoryCandidate

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

# gemini-3.5-flash-lite: Google's leanest Gemini 3.5-class model,
# positioned for high-volume, low-latency, cost-sensitive workloads —
# the same role Haiku plays for AnthropicProvider (a short conversational
# reply for a personal companion is not a reasoning-heavy task; latency
# and cost matter more here than maximum capability). Confirmed via
# research at implementation time to support function calling / tool use
# and structured output, and to be the current generally-available
# budget tier as of this phase (see README's Phase 10 section for the
# full comparison against gemini-3.6-flash and other tiers). Configurable
# via GEMINI_MODEL regardless.
DEFAULT_MODEL = "gemini-3.5-flash-lite"

# Transient, server-side failures worth a short retry. 429 (quota) is
# deliberately NOT here: retrying within seconds will not clear a quota.
# Found in real use: Google answered 503 "high demand" and, with no
# retry, Lumi immediately dropped to its canned fallback replies.
RETRYABLE_HTTP_CODES = {500, 502, 503, 504}
DEFAULT_RETRY_DELAYS = (1.0, 2.5)


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.8,
        max_tokens: int = 400,
        timeout: int = 20,
        retry_delays=DEFAULT_RETRY_DELAYS,
    ):
        if not api_key:
            raise AIProviderError("Gemini provider requires an API key")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.retry_delays = tuple(retry_delays)

    def generate_response(self, context: AIContext) -> LumiAIResponse:
        system = build_system_prompt(context)
        user = build_user_prompt(context)
        text = self._call(system, user, self.max_tokens)
        return parse_llm_output_to_response(text)

    def extract_memories(self, text: str) -> List[ExtractedMemoryCandidate]:
        system = (
            "You extract durable, worth-remembering facts from short user "
            "messages. Respond only with a JSON array, no other text."
        )
        prompt = build_extraction_prompt(text)
        raw = self._call(system, prompt, max_tokens=300)
        return validate_extracted_candidates(raw)

    def _call(self, system: str, user: str, max_tokens: int) -> str:
        url = f"{API_BASE}/{self.model}:generateContent"

        body = json.dumps(
            {
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {
                    "temperature": self.temperature,
                    "maxOutputTokens": max_tokens,
                },
            }
        ).encode("utf-8")

        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key,
            },
        )

        payload = None
        attempt = 0
        while True:
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as e:
                if e.code in RETRYABLE_HTTP_CODES and attempt < len(self.retry_delays):
                    time.sleep(self.retry_delays[attempt])
                    attempt += 1
                    continue
                body_text = ""
                try:
                    body_text = e.read().decode("utf-8")[:200]
                except Exception:
                    pass
                raise AIProviderError(f"Gemini API error {e.code}: {body_text}") from e
            except urllib.error.URLError as e:
                raise AIProviderError(f"Gemini API unreachable: {e.reason}") from e
            except TimeoutError as e:
                raise AIProviderError("Gemini API timed out") from e
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                raise AIProviderError(f"Gemini API returned unparseable output: {e}") from e

        text = self._extract_text(payload)

        if not text.strip():
            raise AIProviderError("Gemini API returned an empty response")

        return text

    def _extract_text(self, payload: dict) -> str:
        """Pulls the text out of Gemini's response shape
        (candidates[0].content.parts[*].text), tolerating anything
        malformed or missing rather than raising a raw KeyError/IndexError
        — a response that doesn't have the expected shape is exactly as
        much an AIProviderError as a network failure is."""
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            block_reason = ""
            feedback = payload.get("promptFeedback")
            if isinstance(feedback, dict):
                block_reason = feedback.get("blockReason", "")
            raise AIProviderError(
                f"Gemini API returned no candidates"
                + (f" (blocked: {block_reason})" if block_reason else "")
            )

        candidate = candidates[0]
        if not isinstance(candidate, dict):
            raise AIProviderError("Gemini API returned a malformed candidate")

        content = candidate.get("content")
        if not isinstance(content, dict):
            # A finishReason like "MAX_TOKENS" or "SAFETY" can produce a
            # candidate with no content at all.
            finish_reason = candidate.get("finishReason", "unknown")
            raise AIProviderError(f"Gemini API returned no content (finishReason: {finish_reason})")

        parts = content.get("parts")
        if not isinstance(parts, list):
            raise AIProviderError("Gemini API response had no usable parts")

        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        return text
