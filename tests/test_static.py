"""Tests for the static demo builder and routing counts.

These need the cached replay / benchmark data, which is not committed, so they
are skipped in CI (like test_server.py).
"""

import asyncio
import json
from collections import Counter

import pytest

from signalfire.server import BENCHMARK_PATH, REPLAY_PATH, ROUTING_PATH, app

pytestmark = pytest.mark.skipif(
    not REPLAY_PATH.exists() or not BENCHMARK_PATH.exists(),
    reason="replay.jsonl / benchmark.json not built (run make bench)",
)


def test_recorded_static_events_match_benchmark():
    from scripts.make_static import record_stream

    events = asyncio.run(record_stream())
    counts = Counter(ev["event"] for ev in events)
    bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))["arms"]["A"]
    assert counts["message"] == bench["n"]
    assert counts["card"] == bench["board"]
    assert counts["done"] == 1
    done = [ev["data"] for ev in events if ev["event"] == "done"][-1]
    assert done == {"messages_in": bench["n"], "cards": bench["board"]}
    last_counter = [ev["data"] for ev in events if ev["event"] == "counter"][-1]
    assert last_counter["est_cost_usd"] == pytest.approx(bench["est_cost_usd"], rel=1e-4)
    assert last_counter["p50_flag_ms"] == pytest.approx(bench["time_to_flag_ms_median"], rel=1e-6)
    assert last_counter["model_split"]["claude"] == bench["claude_calls"]


def test_quiz_selection_is_fixed_seed_with_five_urgent():
    from signalfire.quiz import build_quiz

    quiz = build_quiz()
    assert quiz["size"] == 20
    assert quiz["urgent_true"] == 5
    assert quiz["seed"] == 42
    assert quiz["time_limit_seconds"] == 60
    assert len({p["id"] for p in quiz["posts"]}) == 20
    assert build_quiz()["posts"] == quiz["posts"]  # deterministic
    for post in quiz["posts"]:
        assert post["text"]
        assert post["human_label"]
        signal = post["signal"]
        assert signal["route"] in ("board", "store")
        assert signal["on_board"] == (signal["route"] == "board")
        assert signal["predicted_label"]
        assert signal["latency_ms"] >= 0

    from fastapi.testclient import TestClient

    from signalfire.server import app

    body = TestClient(app).get("/api/quiz").json()
    assert body["size"] == 20 and body["urgent_true"] == 5


@pytest.mark.skipif(not ROUTING_PATH.exists(), reason="routing.json not built")
def test_routing_counts_match_arm_a():
    from fastapi.testclient import TestClient

    routing = json.loads(ROUTING_PATH.read_text(encoding="utf-8"))
    bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))["arms"]["A"]
    assert routing["first_pass"]["calls"] == bench["n"]
    assert routing["claude_reviewer"]["calls"] == bench["claude_calls"]
    assert (
        routing["first_pass"]["calls"]
        + routing["escalation"]["calls"]
        + routing["claude_reviewer"]["calls"]
        == bench["calls"]
    )
    body = TestClient(app).get("/api/summary").json()
    assert body["routing"]["total_calls"] == bench["calls"]
