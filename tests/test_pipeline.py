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
