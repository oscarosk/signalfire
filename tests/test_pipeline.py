"""Unit tests for the plain-code parts of signalfire.pipeline."""

from signalfire.classify import TriageResult
from signalfire.pipeline import (
    clean,
    escalation_reasons,
    is_retweet,
    route,
    safety_net_triggers,
)


def result(**overrides) -> TriageResult:
    base = dict(
        category="rescue_volunteering_or_donation_effort",
        confidence=0.95,
        possibly_urgent=False,
        reason="x",
    )
    base.update(overrides)
    return TriageResult(**base)


def test_clean_unescapes_and_strips():
    raw = "RT @user: People &amp; kids stranded https://t.co/abc @CMOKerala   please help &gt; now"
    assert clean(raw) == "RT : People & kids stranded please help > now"


def test_is_retweet():
    assert is_retweet("RT @a: hello")
    assert not is_retweet("Hello RT @a")


def test_safety_net_triggers():
    assert "stranded_or_trapped" in safety_net_triggers("family stranded on roof")
    assert "rescue" in safety_net_triggers("please rescue us")
    assert "sos" in safety_net_triggers("#KeralaSOS")
    assert "urgent_need" in safety_net_triggers("we need boat here")
    assert "urgent_need" in safety_net_triggers("Need food for 20 people")
    assert "urgent_need" in safety_net_triggers("need water and medicine")
    assert "phone_number" in safety_net_triggers("call 9847556550")
    assert "phone_number" in safety_net_triggers("contact 96451 97836")
    assert safety_net_triggers("UAE gives Rs 700 crores for flood relief") == []


def test_escalation_rule():
    t = 0.8
    assert escalation_reasons(result(confidence=0.95), [], t) == []
    assert "low_confidence" in escalation_reasons(result(confidence=0.79), [], t)
    assert "p1" in escalation_reasons(result(category="injured_or_dead_people"), [], t)
    assert "possibly_urgent" in escalation_reasons(result(possibly_urgent=True), [], t)
    assert "safety_net" in escalation_reasons(result(), ["stranded_or_trapped"], t)
    assert "excluded_category" in escalation_reasons(result(category="dont_know_cant_judge"), [], t)


def test_route():
    assert route(result(category="requests_or_urgent_needs"), 0.8) == "board"
    assert route(result(confidence=0.5), 0.8) == "board"
    assert route(result(confidence=0.95), 0.8) == "store"
    assert route(result(category="dont_know_cant_judge", confidence=0.99), 0.8) == "board"


def test_route_rule_b_boards_safety_net_hits():
    confident_p2 = result(confidence=0.95)  # would be stored under rule a
    assert route(confident_p2, 0.8) == "store"
    assert route(confident_p2, 0.8, rule="a", safety_net_fired=True) == "store"
    assert route(confident_p2, 0.8, rule="b", safety_net_fired=True) == "board"
    assert route(confident_p2, 0.8, rule="b", safety_net_fired=False) == "store"


def _classification(category: str, confidence: float, possibly_urgent: bool):
    from signalfire.classify import CallRecord, Classification

    triage = result(
        category=category, confidence=confidence, possibly_urgent=possibly_urgent
    )
    record = CallRecord(
        model="stub", latency_ms=1.0, input_tokens=1, output_tokens=1, effort="low"
    )
    return Classification(result=triage, record=record)


class StubClassifier:
    def __init__(self, category, confidence, possibly_urgent):
        self.category, self.confidence, self.possibly_urgent = category, confidence, possibly_urgent

    async def classify(self, text, *, effort="low", previous=None, arm="A"):
        return _classification(self.category, self.confidence, self.possibly_urgent)

    async def aclose(self):
        pass


class StubReviewer:
    def __init__(self, category):
        self.category = category
        self.calls = 0

    async def classify(self, text, *, arm="A"):
        self.calls += 1
        return _classification(self.category, 0.9, False)

    async def aclose(self):
        pass


def test_reviewer_only_runs_when_urgent_but_not_p1():
    import asyncio

    from signalfire.pipeline import Pipeline

    async def run(classifier, reviewer, text):
        async with Pipeline(classifier=classifier, reviewer=reviewer) as pipeline:
            return await pipeline.process("1", text)

    # safety net fired (phone number) but confident non-P1 -> reviewer runs and wins
    classifier = StubClassifier("rescue_volunteering_or_donation_effort", 0.95, False)
    reviewer = StubReviewer("requests_or_urgent_needs")
    out = asyncio.run(run(classifier, reviewer, "collection centre, call 9847556550"))
    assert reviewer.calls == 1
    assert out.review.category == "requests_or_urgent_needs"
    assert out.final.category == "requests_or_urgent_needs"
    assert out.review_reasons == ["safety_net"]
    assert out.route == "board"

    # no triggers, no possibly_urgent, confident non-P1 -> no reviewer call
    classifier = StubClassifier("sympathy_and_support", 0.95, False)
    reviewer = StubReviewer("requests_or_urgent_needs")
    out = asyncio.run(run(classifier, reviewer, "praying for Kerala"))
    assert reviewer.calls == 0
    assert out.review is None
    assert out.route == "store"

    # final is P1 -> no reviewer even though the safety net fired
    classifier = StubClassifier("requests_or_urgent_needs", 0.95, True)
    reviewer = StubReviewer("sympathy_and_support")
    out = asyncio.run(run(classifier, reviewer, "need boats, call 9847556550"))
    assert reviewer.calls == 0
    assert out.final.category == "requests_or_urgent_needs"

    # possibly_urgent non-P1 with no triggers -> reviewer runs
    classifier = StubClassifier("other_relevant_information", 0.95, True)
    reviewer = StubReviewer("requests_or_urgent_needs")
    out = asyncio.run(run(classifier, reviewer, "unclear post about camps"))
    assert reviewer.calls == 1
    assert out.review_reasons == ["possibly_urgent"]


def test_reviewer_disabled_is_not_an_error():
    import asyncio

    from signalfire.pipeline import Pipeline

    async def run():
        classifier = StubClassifier("rescue_volunteering_or_donation_effort", 0.95, False)
        async with Pipeline(
            classifier=classifier, reviewer=None, use_reviewer=False
        ) as pipeline:
            return await pipeline.process("10", "collection centre, call 9847556550")

    out = asyncio.run(run())
    assert out.model_error is None
    assert out.review is None
    assert out.route == "store"


class FailingClassifier(StubClassifier):
    def __init__(self, *args, fail_on=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fail_on = fail_on  # subset of {"first", "second"}
        self.calls = []

    async def classify(self, text, *, effort="low", previous=None, arm="A"):
        stage = "second" if previous is not None else "first"
        self.calls.append(stage)
        if stage in self.fail_on:
            from signalfire.classify import ClassificationError

            raise ClassificationError("HTTP 500 after retries")
        return await super().classify(text, effort=effort, previous=previous, arm=arm)


class FailingReviewer(StubReviewer):
    async def classify(self, text, *, arm="A"):
        self.calls += 1
        raise RuntimeError("anthropic timeout")


def test_failsafe_first_pass_error_routes_to_board():
    import asyncio

    from signalfire.pipeline import NEEDS_HUMAN_CHECK_LANE, Pipeline

    async def run():
        classifier = FailingClassifier(
            "rescue_volunteering_or_donation_effort", 0.95, False, fail_on=("first",)
        )
        reviewer = StubReviewer("requests_or_urgent_needs")
        async with Pipeline(classifier=classifier, reviewer=reviewer) as pipeline:
            out = await pipeline.process("7", "camp needs food, call 9847556550")
        return out, reviewer

    out, reviewer = asyncio.run(run())
    assert out.route == "board"
    assert out.lane == NEEDS_HUMAN_CHECK_LANE
    assert out.model_error and "first pass failed" in out.model_error
    assert out.final.reason == "model error"
    assert out.second_record is None  # no second call after a first-pass failure
    assert reviewer.calls == 0


def test_failsafe_second_pass_error_routes_to_board():
    import asyncio

    from signalfire.pipeline import NEEDS_HUMAN_CHECK_LANE, Pipeline

    async def run():
        # low confidence -> escalated -> second pass fails
        classifier = FailingClassifier(
            "rescue_volunteering_or_donation_effort", 0.5, False, fail_on=("second",)
        )
        reviewer = StubReviewer("requests_or_urgent_needs")
        async with Pipeline(classifier=classifier, reviewer=reviewer) as pipeline:
            return await pipeline.process("8", "unclear relief post")

    out = asyncio.run(run())
    assert out.escalated
    assert out.route == "board"
    assert out.lane == NEEDS_HUMAN_CHECK_LANE
    assert out.model_error and "second pass failed" in out.model_error
    assert out.final.reason == "model error"
    assert out.final.category == "rescue_volunteering_or_donation_effort"  # kept result


def test_failsafe_reviewer_error_routes_to_board():
    import asyncio

    from signalfire.pipeline import NEEDS_HUMAN_CHECK_LANE, Pipeline

    async def run():
        classifier = StubClassifier("rescue_volunteering_or_donation_effort", 0.95, False)
        reviewer = FailingReviewer("requests_or_urgent_needs")
        async with Pipeline(classifier=classifier, reviewer=reviewer) as pipeline:
            out = await pipeline.process("9", "collection centre, call 9847556550")
        return out, reviewer

    out, reviewer = asyncio.run(run())
    assert reviewer.calls == 1
    assert out.route == "board"
    assert out.lane == NEEDS_HUMAN_CHECK_LANE
    assert out.model_error and "claude reviewer failed" in out.model_error
    assert out.final.reason == "model error"
    assert out.final.category == "rescue_volunteering_or_donation_effort"
