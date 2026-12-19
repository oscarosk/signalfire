"""Async Fireworks chat completions client for SignalFire triage.

The model classifies each post into one of the 11 HumAID categories (official
definitions from Alam et al., ICWSM 2021, "HumAID: Human-Annotated Disaster
Incidents Data from Twitter"). Category -> lane/priority mapping happens in code
via ``signalfire.data.LABEL_MAP``.

All product model calls go to model ``auto`` (Nexus Auto), except the optional
third-stage Claude reviewer (``ClaudeReviewer``), which calls Claude Sonnet 5.5
directly through the Anthropic API. Effort is sent as the
top-level ``reasoning_effort`` parameter (``low`` / ``medium`` / ``high``); the
Fireworks reasoning guide documents it for chat completions and ``auto`` accepts
it (see the live smoke test in ``scripts/smoke_classify.py``).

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

import anthropic
import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from signalfire.data import LABEL_MAP

load_dotenv()

BASE_URL = "https://api.fireworks.ai/inference/v1"
MODEL = "auto"
Effort = Literal["low", "medium", "high"]

# Bump when the prompt, schema or few-shot examples change so cached responses
# from an older prompt are not reused.
PROMPT_VERSION = "cat-v2"

HumAIDCategory = Literal[
    "caution_and_advice",
    "sympathy_and_support",
    "requests_or_urgent_needs",
    "displaced_people_and_evacuations",
    "injured_or_dead_people",
    "missing_or_found_people",
    "infrastructure_and_utility_damage",
    "rescue_volunteering_or_donation_effort",
    "other_relevant_information",
    "not_humanitarian",
    "dont_know_cant_judge",
]

# Official HumAID category definitions (Alam et al., ICWSM 2021, Section 4).
CATEGORY_DEFINITIONS: list[tuple[HumAIDCategory, str]] = [
    ("requests_or_urgent_needs", "Reports of urgent needs or supplies such as food, water, clothing, money, medical supplies or blood."),
    ("missing_or_found_people", "Reports of missing or found people due to the disaster event."),
    ("injured_or_dead_people", "Reports of injured or dead people due to the disaster."),
    ("displaced_people_and_evacuations", "People who have relocated due to the crisis, even for a short time (includes evacuations)."),
    ("infrastructure_and_utility_damage", "Reports of any type of damage to infrastructure such as buildings, houses, roads, bridges, power lines, communication poles, or vehicles."),
    ("rescue_volunteering_or_donation_effort", "Reports of any type of rescue, volunteering, or donation efforts such as people being transported to safe places, people being evacuated, people receiving medical aid or food, people in shelter facilities, donation of money, or services."),
    ("caution_and_advice", "Reports of warnings issued or lifted, guidance and tips related to the disaster."),
    ("other_relevant_information", "If the tweet does not belong to any of the above categories, but it still contains important information useful for humanitarian aid."),
    ("sympathy_and_support", "Tweets with prayers, thoughts, and emotional support."),
    ("not_humanitarian", "If the tweet does not convey humanitarian aid-related information."),
    ("dont_know_cant_judge", "If the tweet is irrelevant or cannot be judged due to non-English content."),
]

_DEFS_TEXT = "\n".join(f"- {name}: {definition}" for name, definition in CATEGORY_DEFINITIONS)

SYSTEM_PROMPT = (
    "You triage social media posts written during a disaster for relief coordinators. "
    "Classify one post into exactly one HumAID category, using these official category definitions:\n"
    f"{_DEFS_TEXT}\n\n"
    "Choose the single category that best fits what the post itself reports. A post that asks for, "
    "or announces a need for, supplies, volunteers, donations, doctors or shelter capacity, or "
    "gives a contact for such a need, is requests_or_urgent_needs, even if it mentions donations, "
    "collection points or volunteering. A post reporting help already given, rescues done or money "
    "donated is rescue_volunteering_or_donation_effort. A news report that people were injured or "
    "died is injured_or_dead_people.\n\n"
    "Recall matters most. P1 categories are requests_or_urgent_needs, missing_or_found_people and "
    "injured_or_dead_people. Missing a real P1 is the worst mistake: if a post could plausibly be "
    "one of these, set possibly_urgent to true. Extract need, place, people_count and contact only "
    "if the post states them; never guess. confidence is your probability (0 to 1) that the "
    "category is right. Reply with JSON matching the schema and nothing else."
)

SCHEMA_HINT = """{
  "category": "one of the 11 HumAID category names",
  "confidence": 0.0,
  "possibly_urgent": false,
  "need": "string or null",
  "place": "string or null",
  "people_count": "integer or null",
  "contact": "string or null",
  "reason": "one short sentence"
}"""

# Few-shot examples: one per category, plus three extra requests_or_urgent_needs
# examples (supply drive, collection point, volunteer call). All from train splits
# only (Kerala 2018 unless noted), with @handles, URLs and emoji removed. HumAID
# Kerala has no missing_or_found_people rows in any split, so that category's
# example comes from the Maryland floods 2018 train split; HumAID has no usable
# dont_know_cant_judge train rows, so that category is defined in the prompt but
# has no example. The list is fixed and sent before the post on every call so the
# provider can cache the prefix.
FEW_SHOT: list[tuple[str, dict[str, Any]]] = [
    (
        "Need lunch for about 1000 people at Vypin camp, Kochi. Please do contact Arjun: 96451 97836",
        {"category": "requests_or_urgent_needs", "confidence": 0.95, "possibly_urgent": True,
         "need": "lunch for about 1000 people", "place": "Vypin camp, Kochi", "people_count": 1000,
         "contact": "Arjun: 96451 97836", "reason": "A camp asks for food for 1000 people and gives a contact."},
    ),
    (
        "Bedsheets, Food materials(not cooked - rice, cereals etc) are needed in Amrutha vidyalayam Edappally Rescue Camp. Please pass on the message. Call 9400334093 #KeralaFloods #KeralaFloodRelief #KeralaFloodRescue",
        {"category": "requests_or_urgent_needs", "confidence": 0.93, "possibly_urgent": True,
         "need": "bedsheets and uncooked food materials", "place": "Amrutha Vidyalayam, Edappally",
         "people_count": None, "contact": "9400334093",
         "reason": "A camp announces it needs bedsheets and food materials and gives a contact."},
    ),
    (
        "At Karyavattom university campus based collection centre we are short of following items 1. Water bottles we prefer 1 litre bottle 2. First aid kit 3. Kids ware 4. Underwares 5. Pulses 6. Milk powder 7. Medicines kit 8. Chappals high demand contact 9446872821",
        {"category": "requests_or_urgent_needs", "confidence": 0.92, "possibly_urgent": True,
         "need": "water bottles, first aid kit, clothes, pulses, milk powder, medicine kit, chappals",
         "place": "Karyavattom University campus", "people_count": None, "contact": "9446872821",
         "reason": "A collection centre lists the items it is short of and gives a contact."},
    ),
    (
        "Any volunteers in Chetuva region, please connect. Few people are stuck without food, water or electricity. #verified #keralafloods #requiringhelp #KeralaSOS",
        {"category": "requests_or_urgent_needs", "confidence": 0.9, "possibly_urgent": True,
         "need": "volunteers", "place": "Chetuva", "people_count": None, "contact": None,
         "reason": "Asks for volunteers to help people stuck without food, water or electricity."},
    ),
    (
        "One man is still missing after flash flooding tore down historic Main Street in Ellicott City, Maryland over the weekend",
        {"category": "missing_or_found_people", "confidence": 0.92, "possibly_urgent": True,
         "need": None, "place": "Ellicott City, Maryland", "people_count": 1, "contact": None,
         "reason": "Reports one man missing after flash flooding."},
    ),
    (
        "Over 100 killed in Kerala in just one day as flood crisis worsens",
        {"category": "injured_or_dead_people", "confidence": 0.95, "possibly_urgent": True,
         "need": None, "place": "Kerala", "people_count": None, "contact": None,
         "reason": "Reports more than 100 people killed by the floods."},
    ),
    (
        "Following floods, 20 Kerala families forced to live in a cemetery",
        {"category": "displaced_people_and_evacuations", "confidence": 0.9, "possibly_urgent": False,
         "need": None, "place": "Kerala", "people_count": None, "contact": None,
         "reason": "Reports families displaced from their homes after the floods."},
    ),
    (
        "80 percent of roads demolished in Idukki | Kerala Flood 2018",
        {"category": "infrastructure_and_utility_damage", "confidence": 0.93, "possibly_urgent": False,
         "need": None, "place": "Idukki", "people_count": None, "contact": None,
         "reason": "Reports severe road damage in Idukki."},
    ),
    (
        "UAE Gives Rs 700 Crores For Kerala Floods",
        {"category": "rescue_volunteering_or_donation_effort", "confidence": 0.92, "possibly_urgent": False,
         "need": None, "place": "Kerala", "people_count": None, "contact": None,
         "reason": "Reports a large donation for Kerala flood relief."},
    ),
    (
        "Kerala alerted for heavy rain, asserts IMD",
        {"category": "caution_and_advice", "confidence": 0.88, "possibly_urgent": False,
         "need": None, "place": "Kerala", "people_count": None, "contact": None,
         "reason": "Reports a weather warning issued for heavy rain."},
    ),
    (
        "Indian Railways has restored all affected tracks, normal Rail traffic is being restored from today",
        {"category": "other_relevant_information", "confidence": 0.85, "possibly_urgent": False,
         "need": None, "place": None, "people_count": None, "contact": None,
         "reason": "Update on rail services being restored."},
    ),
    (
        "Praying for everyone affected by the Kerala floods.",
        {"category": "sympathy_and_support", "confidence": 0.95, "possibly_urgent": False,
         "need": None, "place": "Kerala", "people_count": None, "contact": None,
         "reason": "A prayer for people affected by the floods."},
    ),
    (
        "Two disasters. One is flood another is fake news.",
        {"category": "not_humanitarian", "confidence": 0.8, "possibly_urgent": False,
         "need": None, "place": None, "people_count": None, "contact": None,
         "reason": "A comment about fake news that gives no humanitarian information."},
    ),
]


class TriageResult(BaseModel):
    """Model output: a HumAID category plus confidence, urgency flag and extractions."""

    model_config = ConfigDict(extra="ignore")

    category: HumAIDCategory
    confidence: float = Field(ge=0.0, le=1.0)
    possibly_urgent: bool
    need: str | None = None
    place: str | None = None
    people_count: int | None = None
    contact: str | None = None
    reason: str = ""

    @property
    def label(self) -> str:
        """The HumAID label name (same string as the category)."""
        return self.category

    @property
    def lane(self) -> str:
        return LABEL_MAP[self.category][0]

    @property
    def priority(self) -> str | None:
        """P1, P2, P3, or None when the category is excluded from scoring."""
        return LABEL_MAP[self.category][1]


class CallRecord(BaseModel):
    """Per-call bookkeeping required by SPEC.md.

    ``input_tokens`` counts tokens billed at the full input price; tokens served
    from the provider's prompt cache are counted separately in ``cached_tokens``
    (reads) and ``cache_write_tokens`` (first-write), where the API reports them.
    """

    model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    effort: str
    arm: str = "A"
    cached_tokens: int = 0
    cache_write_tokens: int = 0


class RawResponse(BaseModel):
    """Unparsed model response, as stored in the dev cache."""

    model: str
    content: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    effort: str
    arm: str = "A"
    cached_tokens: int = 0
    cache_write_tokens: int = 0

    def record(self) -> CallRecord:
        return CallRecord(
            model=self.model,
            latency_ms=self.latency_ms,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            effort=self.effort,
            arm=self.arm,
            cached_tokens=self.cached_tokens,
            cache_write_tokens=self.cache_write_tokens,
        )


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
        messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for example_text, example_answer in FEW_SHOT:
            messages.append({"role": "user", "content": self._user_content(example_text)})
            messages.append({"role": "assistant", "content": json.dumps(example_answer)})
        user = self._user_content(text)
        if previous is not None:
            first = previous.model_dump_json() if isinstance(previous, TriageResult) else json.dumps(previous)
            user += (
                "\n\nA faster first pass already answered this. Reconsider it carefully "
                f"and correct it if needed:\n{first}"
            )
        if effort == "high":
            user += "\n\nReason carefully before answering; a missed P1 is the worst outcome."
        messages.append({"role": "user", "content": user})
        return {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "reasoning_effort": effort,
        }

    @staticmethod
    def _user_content(text: str) -> str:
        return f"Post:\n{text}\n\nReply with JSON matching this schema:\n{SCHEMA_HINT}"

    async def call_raw(
        self,
        text: str,
        *,
        effort: Effort = "low",
        previous: TriageResult | dict | None = None,
        arm: str = "A",
    ) -> RawResponse:
        payload = self.build_payload(text, effort, previous)
        async with self._semaphore:
            response, latency_ms = await self._post_with_retries(payload)
        body = response.json()
        usage = body.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        cached = int(usage.get("cached_tokens") or details.get("cached_tokens") or 0)
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ClassificationError(f"unexpected response shape: {str(body)[:300]}") from exc
        if not isinstance(content, str):
            # Some models return content blocks with a leading thinking block.
            content = "".join(
                block.get("text", "") for block in content if isinstance(block, dict)
            )
        model = body.get("model", "")
        if model.startswith("accounts/fireworks/models/"):
            model = model.split("/")[-1]  # keep bookkeeping names short
        return RawResponse(
            model=model,
            content=content,
            latency_ms=latency_ms,
            input_tokens=max(prompt_tokens - cached, 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            effort=effort,
            arm=arm,
            cached_tokens=cached,
        )

    async def classify(
        self,
        text: str,
        *,
        effort: Effort = "low",
        previous: TriageResult | dict | None = None,
        arm: str = "A",
    ) -> Classification:
        raw = await self.call_raw(text, effort=effort, previous=previous, arm=arm)
        return Classification(result=parse_result(raw.content), record=raw.record())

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


class ClaudeReviewer:
    """Optional third-stage reviewer: Claude Sonnet 5.5 via the Anthropic API.

    Called only when the safety net fired or ``possibly_urgent`` is true but the
    pipeline's final category is not P1; its answer is final for those messages.
    The system prompt and few-shot examples come first and are byte-identical on
    every call, with ``cache_control`` breakpoints so the provider caches them.
    """

    MODEL = "claude-sonnet-5-5"
    EFFORT = "review"
    # Always the real Anthropic API: an ambient ANTHROPIC_BASE_URL (for example
    # a Fireworks Anthropic-compatible proxy) would otherwise silently redirect
    # these calls away from the Messages API this class targets.
    BASE_URL = "https://api.anthropic.com"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        model: str = MODEL,
        max_concurrency: int = 4,
        max_tokens: int = 2048,
        timeout: float = 120.0,
        base_url: str = BASE_URL,
        client: Any | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if client is None and not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set (see .env.example)")
        self.model = model
        self.max_tokens = max_tokens
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._client = client or anthropic.AsyncAnthropic(
            api_key=self.api_key, timeout=timeout, base_url=base_url
        )

    async def __aenter__(self) -> "ClaudeReviewer":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.close()

    @staticmethod
    def _user_content(text: str) -> str:
        return FireworksClassifier._user_content(text)

    def build_request(self, text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Fixed cacheable prefix first: system prompt, then few-shot turns."""
        system = [
            {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
        ]
        messages: list[dict[str, Any]] = []
        for index, (example_text, example_answer) in enumerate(FEW_SHOT):
            messages.append({"role": "user", "content": self._user_content(example_text)})
            answer = json.dumps(example_answer)
            if index == len(FEW_SHOT) - 1:
                # Cache everything up to and including the last few-shot example.
                content: Any = [
                    {"type": "text", "text": answer, "cache_control": {"type": "ephemeral"}}
                ]
            else:
                content = answer
            messages.append({"role": "assistant", "content": content})
        messages.append({"role": "user", "content": self._user_content(text)})
        return system, messages

    async def call_raw(self, text: str, *, arm: str = "A") -> RawResponse:
        system, messages = self.build_request(text)
        async with self._semaphore:
            started = time.perf_counter()
            response = await self._client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=messages,
            )
            latency_ms = (time.perf_counter() - started) * 1000
        if response.stop_reason == "refusal":
            raise ClassificationError("Claude reviewer refused the request")
        content = "".join(
            getattr(block, "text", "") for block in response.content if getattr(block, "type", "") == "text"
        )
        usage = response.usage
        return RawResponse(
            model=response.model,
            content=content,
            latency_ms=latency_ms,
            input_tokens=int(usage.input_tokens or 0),
            output_tokens=int(usage.output_tokens or 0),
            effort=self.EFFORT,
            arm=arm,
            cached_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
        )

    async def classify(self, text: str, *, arm: str = "A") -> Classification:
        raw = await self.call_raw(text, arm=arm)
        return Classification(result=parse_result(raw.content), record=raw.record())
