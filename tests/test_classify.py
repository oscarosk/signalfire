"""Unit tests for signalfire.classify with a mocked Fireworks response."""

import asyncio
import json

import httpx
import pytest

from signalfire.classify import (
    ClassificationError,
    FireworksClassifier,
    parse_result,
)

REPLY = {
    "lane": "urgent_request",
    "priority": "P1",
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


def test_classify_records_model_latency_and_tokens():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        seen["authorization"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={
                "model": "glm-5p3",
                "choices": [{"message": {"role": "assistant", "content": json.dumps(REPLY)}}],
                "usage": {"prompt_tokens": 321, "completion_tokens": 87},
            },
        )

    async def run():
        async with make_client(handler) as client:
            return await client.classify("Need water in Aluva", effort="low", arm="A")

    out = asyncio.run(run())
    assert out.result.lane == "urgent_request"
    assert out.result.people_count == 12
    assert out.record.model == "glm-5p3"
    assert out.record.input_tokens == 321
    assert out.record.output_tokens == 87
    assert out.record.effort == "low"
    assert out.record.arm == "A"
    assert out.record.latency_ms >= 0
    assert seen["payload"]["model"] == "auto"
    assert seen["payload"]["reasoning_effort"] == "low"
    assert seen["authorization"] == "Bearer test-key"


def test_high_effort_includes_previous_answer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "claude-opus-5-5",
                "choices": [{"message": {"content": json.dumps(REPLY)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    async def run():
        async with make_client(handler) as client:
            first = await client.classify("Need water in Aluva", effort="low")
            return await client.classify(
                "Need water in Aluva", effort="high", previous=first.result
            )

    out = asyncio.run(run())
    payload = seen["payload"]
    assert payload["reasoning_effort"] == "high"
    user = payload["messages"][1]["content"]
    assert "first pass" in user
    assert "urgent_request" in user
    assert out.record.model == "claude-opus-5-5"


def test_retries_then_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(
            200,
            json={
                "model": "glm-5p3",
                "choices": [{"message": {"content": json.dumps(REPLY)}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    async def run():
        async with make_client(handler, max_attempts=3) as client:
            return await client.classify("Need water in Aluva")

    out = asyncio.run(run())
    assert calls["n"] == 3
    assert out.result.priority == "P1"


def test_bad_json_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "glm-5p3",
                "choices": [{"message": {"content": "not json"}}],
                "usage": {},
            },
        )

    async def run():
        async with make_client(handler, max_attempts=1) as client:
            await client.classify("hello")

    with pytest.raises(ClassificationError):
        asyncio.run(run())


def test_parse_result_tolerates_code_fences():
    parsed = parse_result("```json\n" + json.dumps(REPLY) + "\n```")
    assert parsed.lane == "urgent_request"
    assert parsed.confidence == pytest.approx(0.91)
