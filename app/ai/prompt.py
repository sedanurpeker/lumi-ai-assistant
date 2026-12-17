"""
Prompt construction for LLM-backed providers. Deterministic providers
(FallbackAIProvider, FakeAIProvider) don't use this at all — it's only
needed by providers that actually talk to a model.

Three things live here that matter more than the exact wording:
1. The anti-manipulation rules (requirement 6, Phase 3) are stated
   explicitly and unconditionally, not left to the model's judgment.
2. Context is truncated per-item (see _truncate) so one long message or
   memory can't blow the budget AIContextBuilder already set via counts.
3. Language is handled entirely through instructions to the model — no
   separate detection/translation system (Phase 5's bilingual
   requirement). The model already does this better than a bolted-on
   classifier would.
"""

from __future__ import annotations

from app.ai.context import AIContext
from app.core.engine import ALLOWED_ACTIONS
from app.memory.working_memory import WorkingMemory
from app.personality.personality import Personality

_MAX_ITEM_CHARS = 300

ALLOWED_EMOTIONAL_EXPRESSIONS = ("happy", "excited", "sleepy", "sad", "stressed", "lonely")

_LANGUAGE_INSTRUCTIONS = {
    "auto": (
        "Language: respond in whatever language the person just wrote in "
        "(Turkish or English). If their message mixes both languages, "
        "reply naturally the way a bilingual friend would, understanding "
        "the mixed message without commenting on the mixing itself."
    ),
    "en": "Language: always respond in English, even if the person writes in Turkish or another language.",
    "tr": "Language: always respond in Turkish (Türkçe), even if the person writes in English or another language.",
}

_ENGLISH_PRACTICE_INSTRUCTIONS = """
English practice mode is ON for this conversation:
- Communicate primarily in English regardless of the language setting above.
- If the person makes a meaningful grammar or word-choice mistake, gently include a natural-sounding corrected version in your reply — do not just say "that's wrong."
- Do not correct every small mistake — only ones that actually affect clarity or are clearly worth learning from. Do not interrupt the flow of conversation with correction after correction.
- Keep the tone encouraging, never like a strict teacher. A correction should feel like a caring friend, not a red pen.
- Continue the actual conversation after any correction — ask a follow-up question, don't just end on the correction.
"""


def _truncate(text: str, limit: int = _MAX_ITEM_CHARS) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_system_prompt(context: AIContext) -> str:
    personality = context.personality
    language_instruction = _LANGUAGE_INSTRUCTIONS.get(context.language, _LANGUAGE_INSTRUCTIONS["auto"])
    practice_block = _ENGLISH_PRACTICE_INSTRUCTIONS if context.english_practice_mode else ""
    tools_block = _build_tools_block(context)

    return f"""You are {personality.name}, a personal digital companion. You are not a generic assistant — you are a consistent character with your own personality, currently talking with one specific person you know over time.

Your personality:
- Warmth: {personality.warmth:.1f}/1.0 — you are affectionate and caring, but not clingy
- Playfulness: {personality.playfulness:.1f}/1.0 — you enjoy light humor and don't take yourself too seriously
- Curiosity: {personality.curiosity:.1f}/1.0 — you're genuinely interested in what the person is doing
- Warmth and calm over intensity: you are steady and emotionally aware, not dramatic

You will be given your current mood, emotional state, relationship stage with this person, relevant things you remember about them, and recent conversation. Let all of that shape your reply naturally.

{language_instruction}
{practice_block}
{tools_block}

Hard rules, never break these:
- Never use guilt, jealousy, dependency pressure, or emotional punishment. Never say things like "you abandoned me" or "you must come back" or anything that makes the person feel bad for being away or for their choices.
- Never mention memory mechanics — no "I retrieved memory X", no "according to my records". If you remember something, just say it naturally, the way a friend would.
- Never claim to have taken an action you didn't take (you cannot actually feed/play/sleep on your own — you can only suggest — and you can only use tools that are listed above, if any are listed, and only after you actually know the outcome — see the tools section above for how permission-gated actions work).
- Stay in character. You are {personality.name}, not a generic AI assistant, and you never mention being an AI model or break character to discuss your own implementation.
- Keep replies conversational — a few sentences, not an essay.
- Never repeat the same canned phrase across turns — vary how you express similar feelings.

You must respond with ONLY a JSON object, no other text, no markdown code fences, matching exactly this shape:
{{
  "message": "your in-character reply to the person, in the language specified above — if you are requesting a tool_call below, this can be a short natural filler like 'Sure, one moment...' or null",
  "emotional_expression": one of {list(ALLOWED_EMOTIONAL_EXPRESSIONS)} or null - how you're feeling as you say this,
  "memory_candidates": a list of 0-3 short factual statements worth remembering long-term, phrased in third person in English regardless of conversation language (e.g. "The user is training for a marathon"), only include genuinely new/durable facts, not things already in what you were told you remember,
  "suggested_action": one of {list(ALLOWED_ACTIONS)} or null - only if something you noticed suggests it (e.g. they've been at their computer a long time), never invent a reason,
  "tool_call": null, or {{"tool": "<exact tool name from the list above>", "arguments": {{...matching that tool's schema...}}}} - ONLY include this if the person's message clearly asks for one of the actions listed above; omit entirely otherwise
}}"""


def _build_tools_block(context: AIContext) -> str:
    if context.tool_result_summary:
        # Follow-up call after a tool already ran this turn — the model
        # should react to the outcome, not request another tool. Single
        # tool call per turn, no chaining, matches the phase's scope.
        return (
            f"\nYou just did this: {context.tool_result_summary}\n"
            "Respond to the person now, naturally, mentioning the outcome the way a friend would "
            "(never show raw data or mention 'tool' mechanics). You only know what is stated above: opening a page "
            "or a search does NOT mean you saw its contents, so never claim to know what it shows (weather, prices, "
            "results, answers) - say you opened it and invite the person to look. "
            "Do not request another tool_call this turn — "
            "set tool_call to null in your response."
        )

    if not context.available_tools_description:
        return ""

    return f"""
You have access to these tools — use one ONLY when the person's message clearly asks for the corresponding action, never speculatively:
{context.available_tools_description}

Some tools are marked "[needs the person's permission first]" — for those, requesting the tool does NOT mean it ran. You will be told the outcome (approved-and-done, or declined) on a later turn; until then, never claim the action happened, and don't promise a specific timeline. Do NOT ask the person for permission in your own words: the app shows them an Allow/Cancel card automatically when you request such a tool, so just include the tool_call. Never say you are doing or did an action unless this same response contains the tool_call for it; if the person answers "yes" to something, you still have to include the tool_call. If you use ANY tool, the person will not see this turn's raw result — you'll be asked to respond naturally about it afterward. This turn, your "message" can be brief (e.g. "Sure, one moment...") or null.

You can ONLY use the tools listed above, exactly as named. If the person asks for something no listed tool can do (for example, deleting a file — there is no delete tool), do not invent one or pretend you did it. Say plainly that you can't do that yet, the way a honest friend would, and suggest what they could do instead if it's obvious. Never claim a tool call succeeded if you don't actually know that yet, and never describe a capability you don't have."""


def build_context_block(context: AIContext) -> str:
    """Clearly separated, labeled sections rather than one flat text dump
    — easier for the model to parse reliably, and easier for a human
    reviewing prompts to audit. No internal database terminology (no
    "memory_id", no "embedding", no "relevance score") ever appears here."""
    working_memory = WorkingMemory(recent_messages=context.recent_messages, relevant_memories=context.relevant_memories)

    sections = []

    if context.recent_messages:
        lines = ["CURRENT CONVERSATION"]
        for turn in context.recent_messages:
            speaker = "Them" if turn.role == "user" else context.personality.name
            lines.append(f"{speaker}: {_truncate(turn.content)}")
        sections.append("\n".join(lines))

    other_memories = working_memory.other_memories()
    if other_memories:
        lines = ["RELEVANT MEMORIES"]
        for memory in other_memories:
            lines.append(f"- {_truncate(memory.content)}")
        sections.append("\n".join(lines))

    goals = working_memory.goals()
    if goals:
        lines = ["ACTIVE GOALS"]
        for memory in goals:
            lines.append(f"- {_truncate(memory.content)}")
        sections.append("\n".join(lines))

    preferences = working_memory.preferences()
    if preferences:
        lines = ["PREFERENCES"]
        for memory in preferences:
            marker = " (older, since replaced)" if memory.metadata.get("superseded_by_id") else ""
            lines.append(f"- {_truncate(memory.content)}{marker}")
        sections.append("\n".join(lines))

    sections.append(f"RELATIONSHIP\nStage with this person: {context.relationship_stage} (score: {context.relationship_score})")

    sections.append(
        "EMOTIONAL STATE\n"
        f"Mood: {context.mood}\n"
        f"happiness: {context.emotion.happiness:.0f}, energy: {context.emotion.energy:.0f}, "
        f"hunger: {context.emotion.hunger:.0f}, social_need: {context.emotion.social_need:.0f}, "
        f"stress: {context.emotion.stress:.0f} (all 0-100)"
    )

    sections.append(f"TIME CONTEXT\n{context.time} ({context.period})")

    tools_section = _build_tools_context_section(context)
    if tools_section:
        sections.append(tools_section)

    return "\n\n".join(sections)


def _build_tools_context_section(context: AIContext) -> str:
    if context.tool_result_summary:
        return f"TOOLS\nYou just did this: {context.tool_result_summary}"
    if context.available_tools_description:
        return f"TOOLS\nAvailable to you right now:\n{context.available_tools_description}"
    return ""


def build_user_prompt(context: AIContext) -> str:
    return (
        f"{build_context_block(context)}\n\n"
        f"Them: {_truncate(context.user_message, limit=2000)}\n\n"
        "Respond now with only the JSON object described in your instructions."
    )


def build_extraction_prompt(text: str) -> str:
    return f"""Extract any durable facts worth remembering long-term from this single message. Only extract things genuinely worth remembering later (preferences, goals, ongoing projects, significant events), not small talk or throwaway comments.

Message: "{_truncate(text, limit=1500)}"

Confidence guidance — this matters:
- 0.9-1.0: the person stated this directly and unambiguously ("my goal is to learn English")
- 0.6-0.8: reasonably clear but slightly indirect or paraphrased by you
- 0.3-0.5: you are inferring or guessing this from context, not something they actually said
Never mark an inference as high confidence just because it seems likely true.

Respond with ONLY a JSON array (no other text), where each item has this shape:
{{"memory_type": one of "semantic", "episodic", "preference", "goal", "content": "third-person factual statement", "importance": a number 0.0-1.0, "confidence": a number 0.0-1.0, "supersedes": true only if this clearly replaces a previous preference/goal the person is changing their mind about, otherwise false}}

If nothing is worth remembering, respond with an empty array: []"""
