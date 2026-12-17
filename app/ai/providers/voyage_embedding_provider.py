"""
Real embedding provider backed by Voyage AI. Chosen after a quick market
check (see README's Phase 7 section for the reasoning) over bundling a
local model like sentence-transformers/BGE-M3: those require a heavy
ML dependency (PyTorch et al.) that would balloon install size and
contradict this project's "local dev simplicity" and "no overengineering"
principles for what's still a personal-project scale of memory. Voyage AI
is Anthropic's own recommended embedding partner, has strong published
multilingual (including Turkish) retrieval quality, and — like
AnthropicProvider — needs nothing more than a single JSON-in/JSON-out
HTTPS call via urllib, so no new dependency is added either way.

Like AnthropicProvider, this is real, working code, constructed only when
configured, and untested against a live API key in this environment — see
README for the same honesty note that applies to AnthropicProvider.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import List

from app.ai.embeddings import EmbeddingProviderError

API_URL = "https://api.voyageai.com/v1/embeddings"

# voyage-3.5-lite: good multilingual quality (including Turkish) at low
# cost/latency — appropriate for a memory system embedding short personal
# statements, not long documents. Configurable via EMBEDDING_MODEL
# regardless.
DEFAULT_MODEL = "voyage-3.5-lite"
DEFAULT_DIMENSIONS = 512


class VoyageEmbeddingProvider:
    name = "voyage"

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, dimensions: int = DEFAULT_DIMENSIONS, timeout: int = 15):
        if not api_key:
            raise EmbeddingProviderError("Voyage embedding provider requires an API key")
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions
        self.timeout = timeout

    def embed(self, text: str) -> List[float]:
        body = json.dumps(
            {
                "input": [text],
                "model": self.model,
                "output_dimension": self.dimensions,
            }
        ).encode("utf-8")

        request = urllib.request.Request(
            API_URL,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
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
            raise EmbeddingProviderError(f"Voyage API error {e.code}: {body_text}") from e
        except urllib.error.URLError as e:
            raise EmbeddingProviderError(f"Voyage API unreachable: {e.reason}") from e
        except (TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as e:
            raise EmbeddingProviderError(f"Voyage API returned unusable output: {e}") from e

        try:
            return payload["data"][0]["embedding"]
        except (KeyError, IndexError, TypeError) as e:
            raise EmbeddingProviderError(f"Voyage API response missing embedding data: {e}") from e
