"""Async Fireworks chat completions client for SignalFire triage.

All product model calls go to model ``auto`` (Nexus Auto). Effort is sent as the
top-level ``reasoning_effort`` parameter (``low`` / ``medium`` / ``high``), which
the Fireworks reasoning guide documents for chat completions; the Nexus Auto page
itself only documents effort as a harness setting, so ``auto`` support is checked
by the live smoke test in ``scripts/smoke_classify.py``.

API keys are read from the environment (``.env`` via python-dotenv) and are never
printed or logged.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError

load_dotenv()

BASE_URL = "https://api.fireworks.ai/inference/v1"
MODEL = "auto"
Effort = Literal["low", "medium", "high"]

SYSTEM_PROMPT = (
    "You triage social media posts written during a disaster for relief coordinators. "
    "Classify one post. P1 means a person needs help now (a request for rescue, food, "
    "water, medicine or shelter; a missing or found person; someone injured or dead). "
    "P2 means useful situational information (damage, displacement, volunteering or "
    "donations). P3 means everything else (advice, sympathy, news, unrelated). Missing "
    "a real P1 is the worst mistake: if a post could plausibly be P1, set "
    "possibly_urgent to true. Extract need, place, people_count and contact only if "
    "the post states them; never guess. Reply with JSON matching the schema and "
    "nothing else."
)

SCHEMA_HINT = """{
  "lane": "urgent_request | missing_found | injured | other_p2 | background",
  "priority": "P1 | P2 | P3",
  "confidence": 0.0,
  "possibly_urgent": false,
  "need": "string or null",
  "place": "string or null",
  "people_count": "integer or null",
  "contact": "string or null",
  "reason": "one short sentence"
}"""


class TriageResult(BaseModel):
    """The JSON schema in SPEC.md."""

    model_config = ConfigDict(extra="ignore")

    lane: Literal["urgent_request", "missing_found", "injured", "other_p2", "background"]
    priority: Literal["P1", "P2", "P3"]
    confidence: float = Field(ge=0.0, le=1.0)
    possibly_urgent: bool
    need: str | None = None
    place: str | None = None
    people_count: int | None = None
    contact: str | None = None
    reason: str = ""


class CallRecord(BaseModel):
    """Per-call bookkeeping required by SPEC.md."""

    model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    effort: str
    arm: str = "A"


class Classification(BaseModel):
    result: TriageResult
    record: CallRecord


class ClassificationError(RuntimeError):
    """Raised when a call fails permanently or returns unusable JSON."""


def parse_result(content: str) -> TriageResult:
    """Parse the model reply, tolerating code fences and surrounding prose."""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[: -3]
        text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ClassificationError(f"no JSON object in model reply: {content[:200]!r}")
    try:
        return TriageResult.model_validate(json.loads(text[start : end + 1]))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ClassificationError(f"invalid triage JSON: {exc}") from exc


class FireworksClassifier:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        anthropic_api_key: str | None = None,
        base_url: str = BASE_URL,
        model: str = MODEL,
        max_concurrency: int = 8,
        max_attempts: int = 4,
        timeout: float = 90.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("FIREWORKS_API_KEY")
        if not self.api_key:
            raise RuntimeError("FIREWORKS_API_KEY is not set (see .env.example)")
        self.anthropic_api_key = anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")
        self.model = model
        self.max_attempts = max_attempts
        self._semaphore = asyncio.Semaphore(max_concurrency)
        headers = {"Authorization": f"Bearer {self.api_key}"}
        # Closed-model turns need the provider key; a request header takes
        # precedence over an account-level Provider Key.
        if self.anthropic_api_key:
            headers["x-anthropic-api-key"] = self.anthropic_api_key
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            transport=transport,
        )

    async def __aenter__(self) -> "FireworksClassifier":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def build_payload(
        self,
        text: str,
        effort: Effort = "low",
        previous: TriageResult | dict | None = None,
    ) -> dict[str, Any]:
        user = f"Post:\n{text}\n\nReply with JSON matching this schema:\n{SCHEMA_HINT}"
        if previous is not None:
            first = previous.model_dump_json() if isinstance(previous, TriageResult) else json.dumps(previous)
            user += (
                "\n\nA faster first pass already answered this. Reconsider it carefully "
                f"and correct it if needed:\n{first}"
            )
        if effort == "high":
            user += "\n\nReason carefully before answering; a missed P1 is the worst outcome."
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "reasoning_effort": effort,
        }

    async def classify(
        self,
        text: str,
        *,
        effort: Effort = "low",
        previous: TriageResult | dict | None = None,
        arm: str = "A",
    ) -> Classification:
        payload = self.build_payload(text, effort, previous)
        async with self._semaphore:
            response, latency_ms = await self._post_with_retries(payload)
        body = response.json()
        usage = body.get("usage") or {}
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ClassificationError(f"unexpected response shape: {str(body)[:300]}") from exc
        if not isinstance(content, str):
            # Some models return content blocks with a leading thinking block.
            content = "".join(
                block.get("text", "") for block in content if isinstance(block, dict)
            )
        record = CallRecord(
            model=body.get("model", ""),
            latency_ms=latency_ms,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            effort=effort,
            arm=arm,
        )
        return Classification(result=parse_result(content), record=record)

    async def _post_with_retries(self, payload: dict[str, Any]) -> tuple[httpx.Response, float]:
        last_error: Exception | None = None
        for attempt in range(self.max_attempts):
            started = time.perf_counter()
            try:
                response = await self._client.post("/chat/completions", json=payload)
                latency_ms = (time.perf_counter() - started) * 1000
                if response.status_code == 429 or response.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"retryable status {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                if response.status_code >= 400:
                    # Never include headers (and therefore keys) in error text.
                    raise ClassificationError(
                        f"HTTP {response.status_code}: {response.text[:300]}"
                    )
                return response, latency_ms
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_error = exc
                if attempt == self.max_attempts - 1:
                    break
                delay = min(2**attempt, 8) + random.uniform(0, 0.5)
                await asyncio.sleep(delay)
        raise ClassificationError(f"request failed after {self.max_attempts} attempts: {last_error}")
