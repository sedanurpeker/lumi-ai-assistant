import pytest

from app.ai.provider import AIProviderError
from app.ai.response import (
    parse_llm_output_to_response,
    validate_extracted_candidates,
    try_parse_json,
    strip_code_fences,
)


# ---------------------------------------------------------------- JSON parsing

def test_try_parse_json_valid():
    assert try_parse_json('{"message": "hi"}') == {"message": "hi"}


def test_try_parse_json_invalid_returns_none():
    assert try_parse_json("not json at all") is None


def test_strip_code_fences_removes_markdown():
    text = '```json\n{"message": "hi"}\n```'
    assert strip_code_fences(text) == '{"message": "hi"}'


# ---------------------------------------------------------------- response parsing

def test_parse_valid_json_response():
    raw = '{"message": "Hi there!", "emotional_expression": "happy", "memory_candidates": [], "suggested_action": null}'
    response = parse_llm_output_to_response(raw)
    assert response.message == "Hi there!"
    assert response.emotional_expression == "happy"
    assert response.suggested_action is None


def test_parse_response_wrapped_in_code_fence():
    raw = '```json\n{"message": "Hey!"}\n```'
    response = parse_llm_output_to_response(raw)
    assert response.message == "Hey!"


def test_parse_non_json_text_becomes_plain_message():
    """A model that ignores the JSON instruction still produces a usable reply."""
    response = parse_llm_output_to_response("Hey! Just talking normally, no JSON here.")
    assert "talking normally" in response.message


def test_parse_empty_response_raises():
    with pytest.raises(AIProviderError):
        parse_llm_output_to_response("   ")


def test_parse_rejects_missing_message_field():
    with pytest.raises(AIProviderError):
        parse_llm_output_to_response('{"emotional_expression": "happy"}')


def test_parse_drops_invalid_emotional_expression():
    raw = '{"message": "hi", "emotional_expression": "furious"}'
    response = parse_llm_output_to_response(raw)
    assert response.emotional_expression is None  # "furious" isn't a real Lumi mood, silently dropped


def test_parse_drops_invalid_suggested_action():
    raw = '{"message": "hi", "suggested_action": "dance"}'
    response = parse_llm_output_to_response(raw)
    assert response.suggested_action is None


def test_parse_accepts_valid_suggested_action():
    raw = '{"message": "Want to play?", "suggested_action": "play"}'
    response = parse_llm_output_to_response(raw)
    assert response.suggested_action == "play"


def test_parse_truncates_overlong_message():
    long_message = "x" * 5000
    raw = f'{{"message": "{long_message}"}}'
    response = parse_llm_output_to_response(raw)
    assert len(response.message) <= 2000


def test_parse_caps_memory_candidates_to_three():
    raw = '{"message": "hi", "memory_candidates": ["a", "b", "c", "d", "e"]}'
    response = parse_llm_output_to_response(raw)
    assert len(response.memory_candidates) == 3


def test_parse_filters_non_string_memory_candidates():
    raw = '{"message": "hi", "memory_candidates": ["valid one", 123, null, {"nested": true}]}'
    response = parse_llm_output_to_response(raw)
    assert response.memory_candidates == ["valid one"]


def test_parse_ignores_unknown_legacy_tool_intent_field():
    """The old placeholder field name from before Phase 6's real tool
    system existed — a model sending it (instead of the current
    structured `tool_call`) should just be ignored, not crash parsing."""
    raw = '{"message": "hi", "tool_intent": "open_shell"}'
    response = parse_llm_output_to_response(raw)
    assert response.message == "hi"
    assert response.tool_call is None


# ---------------------------------------------------------------- extraction candidate parsing

def test_validate_extracted_candidates_happy_path():
    raw = '[{"memory_type": "goal", "content": "The user wants to learn Spanish", "importance": 0.7, "confidence": 0.9}]'
    candidates = validate_extracted_candidates(raw)
    assert len(candidates) == 1
    assert candidates[0].memory_type.value == "goal"
    assert candidates[0].source == "llm_extracted"


def test_validate_extracted_candidates_drops_invalid_type():
    raw = '[{"memory_type": "nonsense", "content": "x", "importance": 0.5, "confidence": 0.5}]'
    assert validate_extracted_candidates(raw) == []


def test_validate_extracted_candidates_drops_missing_content():
    raw = '[{"memory_type": "goal", "importance": 0.5, "confidence": 0.5}]'
    assert validate_extracted_candidates(raw) == []


def test_validate_extracted_candidates_clamps_out_of_range_values():
    raw = '[{"memory_type": "semantic", "content": "x", "importance": 5.0, "confidence": -2.0}]'
    candidates = validate_extracted_candidates(raw)
    assert len(candidates) == 1
    assert 0.0 <= candidates[0].importance <= 1.0
    assert 0.0 <= candidates[0].confidence <= 1.0


def test_validate_extracted_candidates_partial_failure_keeps_valid_ones():
    raw = (
        '[{"memory_type": "goal", "content": "valid", "importance": 0.5, "confidence": 0.5},'
        '{"memory_type": "bogus", "content": "invalid", "importance": 0.5, "confidence": 0.5}]'
    )
    candidates = validate_extracted_candidates(raw)
    assert len(candidates) == 1
    assert candidates[0].content == "valid"


def test_validate_extracted_candidates_non_list_returns_empty():
    assert validate_extracted_candidates('{"not": "a list"}') == []


def test_validate_extracted_candidates_empty_array():
    assert validate_extracted_candidates("[]") == []
