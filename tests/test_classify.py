"""Unit tests for signalfire.classify with a mocked Fireworks response."""

import asyncio
import json

import httpx
import pytest

from signalfire.classify import (
    FEW_SHOT,
    PROMPT_VERSION,
    ClassificationError,
    FireworksClassifier,
    parse_result,
)

REPLY = {
    "category": "requests_or_urgent_needs",
    "confidence": 0.91,
    "possibly_urgent": True,
    "need": "drinking water",
    "place": "Aluva",
    "people_count": 12,
    "contact": None,
    "reason": "Family stranded without water.",
}


def make_client(handler, **kwargs):
    return FireworksClassifier(
        api_key="test-key",
        anthropic_api_key=None,
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def ok_response(content: str, model: str = "glm-5p3") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 321, "completion_tokens": 87},
        },
    )


def test_classify_records_model_latency_and_tokens():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        seen["authorization"] = request.headers.get("authorization")
        return ok_response(json.dumps(REPLY))

    async def run():
        async with make_client(handler) as client:
            return await client.classify("Need water in Aluva", effort="low", arm="A")

    out = asyncio.run(run())
    assert out.result.category == "requests_or_urgent_needs"
    assert out.result.lane == "urgent_request"
    assert out.result.priority == "P1"
    assert out.result.people_count == 12
    assert out.record.model == "glm-5p3"
    assert out.record.input_tokens == 321
    assert out.record.output_tokens == 87
    assert out.record.effort == "low"
    assert out.record.arm == "A"
    assert out.record.latency_ms >= 0
    payload = seen["payload"]
    assert payload["model"] == "auto"
    assert payload["reasoning_effort"] == "low"
    assert seen["authorization"] == "Bearer test-key"
    # system prompt + 2 messages per few-shot example + the post
    assert len(payload["messages"]) == 1 + 2 * len(FEW_SHOT) + 1


def test_category_maps_to_lane_and_priority():
    for category, lane, priority in [
        ("missing_or_found_people", "missing_found", "P1"),
        ("injured_or_dead_people", "injured", "P1"),
        ("rescue_volunteering_or_donation_effort", "other_p2", "P2"),
        ("sympathy_and_support", "background", "P3"),
        ("dont_know_cant_judge", "excluded", None),
    ]:
        result = parse_result(json.dumps({**REPLY, "category": category}))
        assert (result.lane, result.priority) == (lane, priority)


def test_high_effort_includes_previous_answer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        return ok_response(json.dumps(REPLY), model="claude-opus-5-5")

    async def run():
        async with make_client(handler) as client:
            first = await client.classify("Need water in Aluva", effort="low")
            return await client.classify(
                "Need water in Aluva", effort="high", previous=first.result
            )

    out = asyncio.run(run())
    payload = seen["payload"]
    assert payload["reasoning_effort"] == "high"
    user = payload["messages"][-1]["content"]
    assert "first pass" in user
    assert "requests_or_urgent_needs" in user
    assert out.record.model == "claude-opus-5-5"


def test_retries_then_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, json={"error": "rate limited"})
        return ok_response(json.dumps(REPLY))

    async def run():
        async with make_client(handler, max_attempts=3) as client:
            return await client.classify("Need water in Aluva")

    out = asyncio.run(run())
    assert calls["n"] == 3
    assert out.result.priority == "P1"


def test_bad_json_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return ok_response("not json")

    async def run():
        async with make_client(handler, max_attempts=1) as client:
            await client.classify("hello")

    with pytest.raises(ClassificationError):
        asyncio.run(run())


def test_parse_result_tolerates_code_fences():
    parsed = parse_result("```json\n" + json.dumps(REPLY) + "\n```")
    assert parsed.category == "requests_or_urgent_needs"
    assert parsed.confidence == pytest.approx(0.91)


def test_few_shot_examples_are_valid():
    assert PROMPT_VERSION == "cat-v2"
    categories = [ex["category"] for _, ex in FEW_SHOT]
    # one example per category that has usable train rows, plus three extra
    # requests_or_urgent_needs examples (supply drive, collection point,
    # volunteer call)
    assert categories.count("requests_or_urgent_needs") == 4
    assert len(categories) == len(set(categories)) + 3
    assert "missing_or_found_people" in categories
    for text, ex in FEW_SHOT:
        assert "@" not in text and "http" not in text
        parse_result(json.dumps(ex))  # each example matches the schema


def test_cached_tokens_are_split_out_of_input_tokens():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "glm-5p3",
                "choices": [{"message": {"role": "assistant", "content": json.dumps(REPLY)}}],
                "usage": {"prompt_tokens": 500, "completion_tokens": 87, "cached_tokens": 400},
            },
        )

    async def run():
        async with make_client(handler) as client:
            return await client.call_raw("Need water in Aluva", effort="low")

    raw = asyncio.run(run())
    assert raw.input_tokens == 100
    assert raw.cached_tokens == 400
    assert raw.record().cached_tokens == 400


def test_claude_reviewer_request_has_cacheable_prefix():
    from signalfire.classify import SYSTEM_PROMPT, ClaudeReviewer

    reviewer = ClaudeReviewer(api_key="test-key")
    system, messages = reviewer.build_request("Need water in Aluva")
    other_system, other_messages = reviewer.build_request("Another post entirely")

    assert [b["text"] for b in system] == [SYSTEM_PROMPT]
    assert system[0]["cache_control"] == {"type": "ephemeral"}
    assert len(messages) == 2 * len(FEW_SHOT) + 1
    # the fixed prefix (all few-shot turns) is byte-identical across calls
    assert messages[:-1] == other_messages[:-1]
    last_fixed = messages[-2]["content"]
    assert isinstance(last_fixed, list)
    assert last_fixed[0]["cache_control"] == {"type": "ephemeral"}
    assert messages[-1]["role"] == "user"
    assert other_system == system
