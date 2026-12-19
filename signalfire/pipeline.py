"""Per-message pipeline: clean, first pass, safety net, escalate, route.

Recall first: a message that might be urgent is never dropped by a model alone.
The safety net is plain code and forces escalation on recall-oriented keywords,
so a confident-but-wrong first pass cannot stop a message from getting a second
look.
"""

from __future__ import annotations

import html
import re
from typing import Literal

from pydantic import BaseModel

from signalfire.classify import (
    CallRecord,
    ClassificationError,
    FireworksClassifier,
    TriageResult,
)

DEFAULT_THRESHOLD = 0.8

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_HANDLE_RE = re.compile(r"@\w+")
_WS_RE = re.compile(r"\s+")

# Plain-code safety net. Any match forces the escalation call, whatever the
# first pass said. Patterns are deliberately broad: a false trigger costs one
# extra model call, a missed P1 costs a person help.
SAFETY_NET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("stranded_or_trapped", re.compile(r"\b(stranded|trapped|marooned)\b", re.IGNORECASE)),
    ("rescue", re.compile(r"\brescu(e|ed|ing)\b", re.IGNORECASE)),
    ("sos", re.compile(r"(?i)\bsos\b|\w+sos\b|\bsos\w+\b")),
    (
        "urgent_need",
        re.compile(
            r"\bneed(s|ed)?\s+(a\s+|an\s+|some\s+|more\s+|urgent\s+|immediate\s+|immediately\s+)?"
            r"(boat|boats|food|water|drinking water|medicine|medicines|medical|medical help|help|"
            r"shelter|blood|rescue|supplies|clothes|clothing|milk|oxygen|doctor|ambulance|"
            r"baby food|tents|blankets)\b",
            re.IGNORECASE,
        ),
    ),
    ("urgent", re.compile(r"\burgent(ly)?\b", re.IGNORECASE)),
    ("emergency", re.compile(r"\bemergency\b", re.IGNORECASE)),
    (
        "call_for_help",
        re.compile(r"\bhelp (us|me|needed|required)\b|\bplease help\b|\bpls help\b", re.IGNORECASE),
    ),
    ("missing", re.compile(r"\bmissing\b", re.IGNORECASE)),
    # Indian mobile numbers, with or without a +91 prefix or a space after 5 digits,
    # and any bare 10-digit number.
    (
        "phone_number",
        re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)|(?<!\d)\d{10}(?!\d)"),
    ),
]


def clean(text: str) -> str:
    """Unescape HTML entities, strip URLs and @handles, normalise whitespace."""
    text = html.unescape(text)
    text = _URL_RE.sub(" ", text)
    text = _HANDLE_RE.sub(" ", text)
    return _WS_RE.sub(" ", text).strip()


def is_retweet(text: str) -> bool:
    return text.lstrip().upper().startswith("RT @")


def safety_net_triggers(cleaned_text: str) -> list[str]:
    """Names of safety-net patterns that match the cleaned text."""
    return [name for name, pattern in SAFETY_NET_PATTERNS if pattern.search(cleaned_text)]


def escalation_reasons(
    first: TriageResult,
    triggers: list[str],
    threshold: float = DEFAULT_THRESHOLD,
) -> list[str]:
    """Why a message needs the high-effort second call (empty list = no escalation)."""
    reasons: list[str] = []
    if triggers:
        reasons.append("safety_net")
    if first.confidence < threshold:
        reasons.append("low_confidence")
    if first.priority == "P1":
        reasons.append("p1")
    if first.possibly_urgent and first.priority != "P1":
        reasons.append("possibly_urgent")
    if first.priority is None:
        reasons.append("excluded_category")
    return reasons


def route(final: TriageResult, threshold: float = DEFAULT_THRESHOLD) -> Literal["board", "store"]:
    """Board = shown to a human. Everything else is stored and searchable."""
    if final.priority == "P1" or final.priority is None or final.confidence < threshold:
        return "board"
    return "store"


class PipelineOutcome(BaseModel):
    id: str
    text: str
    first: TriageResult
    final: TriageResult
    first_record: CallRecord
    second_record: CallRecord | None = None
    escalated: bool
    escalate_reasons: list[str]
    safety_net_triggers: list[str]
    route: Literal["board", "store"]
    latency_ms: float


class Pipeline:
    def __init__(
        self,
        classifier: FireworksClassifier | None = None,
        threshold: float = DEFAULT_THRESHOLD,
    ) -> None:
        self._owns_classifier = classifier is None
        self.classifier = classifier or FireworksClassifier()
        self.threshold = threshold

    async def __aenter__(self) -> "Pipeline":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_classifier:
            await self.classifier.aclose()

    async def process(
        self,
        tweet_id: str,
        raw_text: str,
        *,
        threshold: float | None = None,
        always_second_pass: bool = False,
    ) -> PipelineOutcome:
        """Run one message through the pipeline.

        ``always_second_pass`` fetches the high-effort answer even when the
        escalation rule would not, so a dev cache can be re-scored at any
        threshold without new API calls. ``escalated`` still reflects the rule.
        """
        limit = self.threshold if threshold is None else threshold
        text = clean(raw_text)
        triggers = safety_net_triggers(text)

        first = await self.classifier.classify(text, effort="low", arm="A")
        reasons = escalation_reasons(first.result, triggers, limit)
        escalated = bool(reasons)

        second = None
        if escalated or always_second_pass:
            second = await self.classifier.classify(
                text, effort="high", previous=first.result, arm="A"
            )

        final = second.result if escalated and second is not None else first.result
        latency = first.record.latency_ms + (second.record.latency_ms if second else 0.0)
        return PipelineOutcome(
            id=str(tweet_id),
            text=text,
            first=first.result,
            final=final,
            first_record=first.record,
            second_record=second.record if second else None,
            escalated=escalated,
            escalate_reasons=reasons,
            safety_net_triggers=triggers,
            route=route(final, limit),
            latency_ms=latency,
        )


__all__ = [
    "DEFAULT_THRESHOLD",
    "Pipeline",
    "PipelineOutcome",
    "SAFETY_NET_PATTERNS",
    "ClassificationError",
    "clean",
    "escalation_reasons",
    "is_retweet",
    "route",
    "safety_net_triggers",
]
