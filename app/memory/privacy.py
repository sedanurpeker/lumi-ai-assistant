"""
Sensible boundaries, not a security product (per the spec's own caution)
— a handful of checks catching the obvious cases: API keys, passwords,
tokens, and opaque high-entropy strings that look like credentials
rather than something a person would actually want Lumi to remember.
This is a coarse safety net, not a guarantee.
"""

from __future__ import annotations

import re

_LABELED_SECRET_PATTERNS = [
    re.compile(r"\bsk-[a-zA-Z0-9_-]{16,}\b"),                       # API-key-shaped tokens (sk-..., sk-ant-..., etc.)
    re.compile(r"\b(?:password|şifre)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"\b(?:api[_ ]?key|token|secret)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"\bBearer\s+[a-zA-Z0-9_.-]{16,}\b"),
]

# For unlabeled strings, only flag genuinely token-shaped ones: a real
# API key/hash mixes case and digits ("aB3xK9pQ..."). A long ordinary
# word, repeated character, or plain sentence doesn't — this is what
# keeps this check from false-positiving on ordinary long content.
_LONG_TOKEN_RE = re.compile(r"\b[a-zA-Z0-9_-]{24,}\b")
_MIN_ENTROPY_CLASSES = 2  # of {has upper, has lower, has digit}


def _looks_like_high_entropy_token(candidate: str) -> bool:
    has_upper = any(c.isupper() for c in candidate)
    has_lower = any(c.islower() for c in candidate)
    has_digit = any(c.isdigit() for c in candidate)
    return sum([has_upper, has_lower, has_digit]) >= _MIN_ENTROPY_CLASSES


def looks_like_secret(content: str) -> bool:
    if any(pattern.search(content) for pattern in _LABELED_SECRET_PATTERNS):
        return True

    return any(_looks_like_high_entropy_token(match) for match in _LONG_TOKEN_RE.findall(content))
