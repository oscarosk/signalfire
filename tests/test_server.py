"""Tests for signalfire.server: summary API, cached replay stream parity with
results/benchmark.json, and static frontend serving."""

import json
import re

import pytest
from fastapi.testclient import TestClient

from signalfire.server import BENCHMARK_PATH, DIST, REPLAY_PATH, app

pytestmark = pytest.mark.skipif(
    not REPLAY_PATH.exists() or not BENCHMARK_PATH.exists(),
    reason="replay.jsonl / benchmark.json not built (run make bench)",
)


def parse_sse(lines):
    events = []
    event = None
    for line in lines:
        if line.startswith("event: "):
            event = line[len("event: "):]
        elif line.startswith("data: "):
            events.append((event, json.loads(line[len("data: "):])))
    return events


def test_summary_api_serves_benchmark_and_config():
    client = TestClient(app)
    response = client.get("/api/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["benchmark"]["split"] == "test"
    assert body["benchmark"]["arms"]["A"]["n"] == 1582
    assert body["config"]["prompt_version"] == "cat-v2"
    assert body["config"]["threshold"] == 0.6
    assert body["summary_md"]


def test_cached_stream_matches_benchmark():
    bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))["arms"]["A"]
    client = TestClient(app)
    with client.stream("GET", "/stream?mode=cached&rate=0") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = parse_sse(response.iter_lines())

    messages = [d for e, d in events if e == "message"]
    cards = [d for e, d in events if e == "card"]
    counters = [d for e, d in events if e == "counter"]
    done = [d for e, d in events if e == "done"]

    assert len(messages) == bench["n"] == 1582
    assert len(cards) == bench["board"] == 353
    assert len(done) == 1
    assert done[0] == {"messages_in": bench["n"], "cards": bench["board"]}

    last = counters[-1]
    assert last["messages_in"] == bench["n"]
    assert last["cards"] == bench["board"]
    assert last["board_share"] == pytest.approx(bench["board_load"], abs=1e-4)
    assert last["p50_flag_ms"] == pytest.approx(bench["time_to_flag_ms_median"], rel=1e-6)
    assert last["p95_flag_ms"] == pytest.approx(bench["time_to_flag_ms_p95"], rel=1e-6)
    assert last["est_cost_usd"] == pytest.approx(bench["est_cost_usd"], rel=1e-4)
    assert last["model_split"]["claude"] == bench["claude_calls"]
    assert last["model_split"]["open"] + last["model_split"]["claude"] == bench["calls"]

    # handles and URLs stripped; timestamps present and ordered
    assert all(m["timestamp"] for m in messages)
    assert [m["timestamp"] for m in messages] == sorted(m["timestamp"] for m in messages)
    for m in messages:
        assert not re.search(r"https?://|www\.|(?:^|\s)@\w+", m["text"])

    # every card carries the full routing path for the detail panel
    assert {"urgent_request", "injured", "missing_found"} <= {c["lane"] for c in cards}
    for c in cards:
        path = c["path"]
        assert path["first"]["model"] and path["first"]["effort"] == "low"
        assert path["final"]["route"] == "board"
        assert path["records"]
        if c["escalated"]:
            assert path["second"] and path["second"]["effort"] == "high"
        if c["claude_reviewed"]:
            assert path["claude_review"]["model"].startswith("claude")
            assert path["claude_review"]["effort"] == "review"
        else:
            assert path["claude_review"] is None
    assert sum(1 for c in cards if c["claude_reviewed"]) == sum(
        1 for line in REPLAY_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line)["claude_review"] is not None
        and json.loads(line)["route"] == "board"
    )


@pytest.mark.skipif(not DIST.exists(), reason="frontend not built")
def test_built_frontend_is_served():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "SignalFire" in response.text
