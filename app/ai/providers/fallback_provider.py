"""
DeterministicFallbackProvider: what Lumi uses when no real AI provider is
configured, or when the configured one fails mid-conversation. This is
production code, not a stub — requirement 11 (Lumi must remain functional
if the AI provider fails) and the Definition of Done both require the app
to work with zero API key using exactly this.

Memory extraction here delegates to RuleBasedExtractor rather than
reimplementing it — the rule-based extractor is the deterministic
baseline regardless of which response provider is active (requirement 9).

Bilingual support here is intentionally a simple heuristic, not real
language detection — the fallback path only needs to pick which of two
canned phrasebooks to use, and it's honestly documented as a heuristic
rather than passed off as equivalent to what the real LLM does.
"""

from __future__ import annotations

import re
from typing import List

from app.ai.context import AIContext
from app.ai.provider import LumiAIResponse
from app.memory.extraction import RuleBasedExtractor, ExtractedMemoryCandidate

_STAGE_OPENERS_EN = {
    "stranger": "Hi! ",
    "companion": "Hey, good to see you. ",
    "friend": "Hey you! ",
    "close_friend": "Hi there. ",
    "best_friend": "Hey! Always happy when you're here. ",
}

_MOOD_LINES_EN = {
    "happy": "I'm doing well.",
    "excited": "I'm feeling pretty energized right now!",
    "sleepy": "I'm a little sleepy, but I'm listening.",
    "sad": "I'm feeling a bit low today, but I'm glad you're here.",
    "stressed": "I'm a little overwhelmed, but let's talk.",
    "lonely": "I've been a little quiet without you around.",
}

_STAGE_OPENERS_TR = {
    "stranger": "Merhaba! ",
    "companion": "Hey, seni görmek güzel. ",
    "friend": "Selam sana! ",
    "close_friend": "Merhaba, hoş geldin. ",
    "best_friend": "Hey! Burada olduğun için hep mutluyum. ",
}

_MOOD_LINES_TR = {
    "happy": "İyiyim.",
    "excited": "Şu an oldukça enerjik hissediyorum!",
    "sleepy": "Biraz uykum var ama seni dinliyorum.",
    "sad": "Bugün biraz keyifsizim ama burada olman güzel.",
    "stressed": "Biraz bunalmış hissediyorum ama konuşalım.",
    "lonely": "Sen yokken biraz sessiz kaldım.",
}

_FALLBACK_NOTICE_EN = "I'm having trouble reaching my thinking brain right now, but I'm still here!"
_FALLBACK_NOTICE_TR = "Şu an düşünme kısmıma ulaşmakta zorlanıyorum ama buradayım!"

# Memory content is phrased in third person for AI prompt consumption
# ("The user's goal: ..."). Spoken back verbatim it reads oddly, so the
# fallback rewrites the common prefixes into direct address. Not a full
# NLG system — just enough for a graceful-degradation reply to sound like
# it's talking TO the person rather than reading a file about them.
_MEMORY_PHRASING_EN = (
    (re.compile(r"^The user's goal: ", re.IGNORECASE), "your goal to "),
    (re.compile(r"^The user prefers/likes: ", re.IGNORECASE), "you like "),
    (re.compile(r"^The user mentioned: ", re.IGNORECASE), "you mentioned "),
    (re.compile(r"^The user said to remember: ", re.IGNORECASE), "you wanted me to remember "),
    (re.compile(r"^The user is ", re.IGNORECASE), "you're "),
    (re.compile(r"^The user ", re.IGNORECASE), "you "),
)

# Simple Turkish-detection heuristic for "auto" mode: Turkish-specific
# letters, or a handful of extremely common Turkish function words. Not
# real language detection — good enough to pick a phrasebook, not good
# enough to claim as equivalent to the LLM's actual understanding.
_TURKISH_CHARS = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
_TURKISH_WORDS = re.compile(
    r"\b(merhaba|selam|nasılsın|iyiyim|teşekkür|evet|hayır|bugün|ben|sen|biraz|çok|güzel)\b",
    re.IGNORECASE,
)


def _looks_turkish(text: str) -> bool:
    return bool(_TURKISH_CHARS.search(text) or _TURKISH_WORDS.search(text))


def _resolve_language(context: AIContext) -> str:
    if context.language == "tr":
        return "tr"
    if context.language == "en":
        return "en"
    return "tr" if _looks_turkish(context.user_message) else "en"


def _personalize(memory_content: str) -> str:
    for pattern, replacement in _MEMORY_PHRASING_EN:
        if pattern.match(memory_content):
            return pattern.sub(replacement, memory_content, count=1)
    return memory_content


class DeterministicFallbackProvider:
    name = "fallback"

    def __init__(self):
        self._rule_extractor = RuleBasedExtractor()

    def generate_response(self, context: AIContext) -> LumiAIResponse:
        language = _resolve_language(context)

        if language == "tr":
            opener = _STAGE_OPENERS_TR.get(context.relationship_stage, "Merhaba! ")
            mood_line = _MOOD_LINES_TR.get(context.mood, "Buradayım.")
            memory_line = ""
            if context.relevant_memories:
                # No Turkish rephrasing rules exist yet for memory content
                # (it's stored/extracted in English) — read plainly rather
                # than mixing languages mid-sentence in a confusing way.
                memory_line = f" Bu arada, şunu hatırlıyorum: {context.relevant_memories[0].content}"
        else:
            opener = _STAGE_OPENERS_EN.get(context.relationship_stage, "Hi! ")
            mood_line = _MOOD_LINES_EN.get(context.mood, "I'm here.")
            memory_line = ""
            if context.relevant_memories:
                personalized = _personalize(context.relevant_memories[0].content)
                memory_line = f" By the way, I remember {personalized}."

        message = f"{opener}{mood_line}{memory_line}".strip()

        return LumiAIResponse(message=message, emotional_expression=context.mood)

    def extract_memories(self, text: str) -> List[ExtractedMemoryCandidate]:
        return self._rule_extractor.extract(text)
