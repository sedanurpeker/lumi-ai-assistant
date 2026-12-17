"""
Real AI provider backed by the Anthropic Messages API. Uses urllib from
the standard library rather than adding a dependency — this is a single
JSON-in/JSON-out POST, not enough surface area to justify a new package.

Only constructed by app.ai.factory when AI_ENABLED is true and an API key
is present. Never imported by anything outside app/ai — LumiEngine,
services, and routes only ever see the AIProvider interface.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import List

from app.ai.context import AIContext
from app.ai.prompt import build_extraction_prompt, build_system_prompt, build_user_prompt
from app.ai.provider import AIProviderError, LumiAIResponse
from app.ai.response import parse_llm_output_to_response, validate_extracted_candidates
from app.memory.extraction import ExtractedMemoryCandidate

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"

# Haiku, not the largest model available: this is a short conversational
# reply for a personal companion, not a reasoning-heavy task. Latency and
# cost matter more here than maximum capability — see README for the full
# reasoning. Configurable via AI_MODEL regardless.
DEFAULT_MODEL = "claude-haiku-4-5-20251001"


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.8,
        max_tokens: int = 400,
        timeout: int = 20,
    ):
        if not api_key:
            raise AIProviderError("Anthropic provider requires an API key")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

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
        body = json.dumps(
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "temperature": self.temperature,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            }
        ).encode("utf-8")

        request = urllib.request.Request(
            API_URL,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": API_VERSION,
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body_text = ""
            try:
                body_text = e.read().decode("utf-8")[:200]
            except Exception:
                pass
            raise AIProviderError(f"Anthropic API error {e.code}: {body_text}") from e
        except urllib.error.URLError as e:
            raise AIProviderError(f"Anthropic API unreachable: {e.reason}") from e
        except TimeoutError as e:
            raise AIProviderError("Anthropic API timed out") from e
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise AIProviderError(f"Anthropic API returned unparseable output: {e}") from e

        blocks = payload.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")

        if not text.strip():
            raise AIProviderError("Anthropic API returned an empty response")

        return text
