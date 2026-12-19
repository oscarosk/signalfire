"""Per-message pipeline: clean, first pass, safety net, escalate, route.

Recall first: a message that might be urgent is never dropped by a model alone.
The safety net is plain code and forces escalation on recall-oriented keywords,
so a confident-but-wrong first pass cannot stop a message from getting a second
look.
"""

from __future__ import annotations

import html
import os
import re
from typing import Literal

from pydantic import BaseModel

from signalfire.classify import (
    CallRecord,
    Classification,
    ClassificationError,
    ClaudeReviewer,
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


def route(
    final: TriageResult,
    threshold: float = DEFAULT_THRESHOLD,
    *,
    rule: Literal["a", "b"] = "a",
    safety_net_fired: bool = False,
) -> Literal["board", "store"]:
    """Board = shown to a human. Everything else is stored and searchable.

    Rule (a): final P1, an excluded category, or low confidence.
    Rule (b): rule (a) or the safety net fired on this message.
    """
    if final.priority == "P1" or final.priority is None or final.confidence < threshold:
        return "board"
    if rule == "b" and safety_net_fired:
        return "board"
    return "store"


MODEL_ERROR_REASON = "model error"
NEEDS_HUMAN_CHECK_LANE = "needs_human_check"


def model_error_result() -> TriageResult:
    """Placeholder triage result for messages whose model calls all failed."""
    return TriageResult(
        category="dont_know_cant_judge",
        confidence=0.0,
        possibly_urgent=True,
        reason=MODEL_ERROR_REASON,
    )


class PipelineOutcome(BaseModel):
    id: str
    text: str
    first: TriageResult
    final: TriageResult
    first_record: CallRecord
    second_record: CallRecord | None = None
    second: TriageResult | None = None
    escalated: bool
    escalate_reasons: list[str]
    safety_net_triggers: list[str]
    route: Literal["board", "store"]
    lane: str
    latency_ms: float
    review: TriageResult | None = None
    review_record: CallRecord | None = None
    review_reasons: list[str] = []
    model_error: str | None = None


class Pipeline:
    def __init__(
        self,
        classifier: FireworksClassifier | None = None,
        reviewer: ClaudeReviewer | None = None,
        threshold: float = DEFAULT_THRESHOLD,
        rule: Literal["a", "b"] = "a",
        use_reviewer: bool = True,
    ) -> None:
        self._owns_classifier = classifier is None
        self.classifier = classifier or FireworksClassifier()
        self._owns_reviewer = reviewer is None and use_reviewer and bool(
            os.environ.get("ANTHROPIC_API_KEY")
        )
        # No Anthropic key, or use_reviewer=False -> the optional Claude
        # reviewer stage is skipped.
        self.reviewer = reviewer if reviewer is not None else (
            ClaudeReviewer() if self._owns_reviewer else None
        )
        self.threshold = threshold
        self.rule = rule
        self.use_reviewer = use_reviewer

    async def __aenter__(self) -> "Pipeline":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_classifier:
            await self.classifier.aclose()
        if self._owns_reviewer and self.reviewer is not None:
            await self.reviewer.aclose()

    async def process(
        self,
        tweet_id: str,
        raw_text: str,
        *,
        threshold: float | None = None,
        always_second_pass: bool = False,
        rule: Literal["a", "b"] | None = None,
    ) -> PipelineOutcome:
        """Run one message through the pipeline.

        ``always_second_pass`` fetches the high-effort answer even when the
        escalation rule would not, so a dev cache can be re-scored at any
        threshold without new API calls. ``escalated`` still reflects the rule.

        Fail-safe: if any model call fails after retries (HTTP error, timeout
        or invalid JSON) the exception is not raised. The message is routed to
        the board with lane ``needs_human_check``, reason ``model error`` and
        the error recorded in ``model_error``.
        """
        limit = self.threshold if threshold is None else threshold
        routing = self.rule if rule is None else rule
        text = clean(raw_text)
        triggers = safety_net_triggers(text)

        model_error: str | None = None
        first: Classification | None = None
        second: Classification | None = None
        review: Classification | None = None
        reasons: list[str] = []
        escalated = False
        review_reasons: list[str] = []
        final: TriageResult | None = None
        latency = 0.0

        try:
            first = await self.classifier.classify(text, effort="low", arm="A")
        except Exception as exc:
            model_error = f"first pass failed: {exc}"
        if first is not None:
            latency += first.record.latency_ms
            reasons = escalation_reasons(first.result, triggers, limit)
            escalated = bool(reasons)
            final = first.result
        if first is not None and model_error is None and (escalated or always_second_pass):
            try:
                second = await self.classifier.classify(
                    text, effort="high", previous=first.result, arm="A"
                )
            except Exception as exc:
                model_error = f"second pass failed: {exc}"
            else:
                latency += second.record.latency_ms
                if escalated:
                    final = second.result

        # Third stage: Claude reviewer. Only when the message still looks urgent
        # (safety net fired or possibly_urgent) but the final category is not P1.
        if model_error is None and final is not None and final.priority != "P1" and (
            triggers or final.possibly_urgent
        ):
            review_reasons = [name for name, on in
                              (("safety_net", bool(triggers)), ("possibly_urgent", final.possibly_urgent)) if on]
            if self.reviewer is None:
                if self.use_reviewer:
                    model_error = "claude reviewer unavailable (no ANTHROPIC_API_KEY)"
                # else: the reviewer stage is disabled on purpose, not an error
            else:
                try:
                    review = await self.reviewer.classify(text, arm="A")
                except Exception as exc:
                    model_error = f"claude reviewer failed: {exc}"
                else:
                    latency += review.record.latency_ms
                    final = review.result

        if model_error is not None:
            # Fail-safe routing: never drop a message because a model call died.
            if final is not None:
                final = final.model_copy(update={"reason": MODEL_ERROR_REASON})
            else:
                final = model_error_result()
            destination: Literal["board", "store"] = "board"
            lane = NEEDS_HUMAN_CHECK_LANE
        else:
            assert final is not None
            destination = route(
                final, limit, rule=routing, safety_net_fired=bool(triggers)
            )
            lane = final.lane

        return PipelineOutcome(
            id=str(tweet_id),
            text=text,
            first=(first.result if first is not None else final),
            final=final,
            first_record=(
                first.record if first is not None
                else CallRecord(
                    model="none", latency_ms=0.0, input_tokens=0, output_tokens=0,
                    effort="none", arm="A",
                )
            ),
            second_record=second.record if second is not None else None,
            second=second.result if second is not None else None,
            escalated=escalated,
            escalate_reasons=reasons,
            safety_net_triggers=triggers,
            route=destination,
            lane=lane,
            latency_ms=latency,
            review=review.result if review is not None else None,
            review_record=review.record if review is not None else None,
            review_reasons=review_reasons,
            model_error=model_error,
        )


__all__ = [
    "DEFAULT_THRESHOLD",
    "MODEL_ERROR_REASON",
    "NEEDS_HUMAN_CHECK_LANE",
    "Pipeline",
    "PipelineOutcome",
    "SAFETY_NET_PATTERNS",
    "ClassificationError",
    "clean",
    "escalation_reasons",
    "is_retweet",
    "model_error_result",
    "route",
    "safety_net_triggers",
]
