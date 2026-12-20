"""FastAPI server: SSE stream (cached replay or live pipeline), summary API,
and the built frontend from web/dist, so one command runs the whole demo.

    uvicorn signalfire.server:app --port 8000

GET /stream?mode=cached|live&rate=20 sends Server-Sent Events (SPEC.md):

- ``message``: id, cleaned text, timestamp
- ``card``: the SPEC.md card fields plus ``claude_reviewed``, ``model_error``
  and ``path`` (full routing path for the detail panel: first pass, safety-net
  triggers, escalation reasons, second pass, Claude review, final decision)
- ``counter``: messages_in, msgs_per_sec, p50_flag_ms, p95_flag_ms, cards,
  board_share, escalation_share, model_split, est_cost_usd
- ``done``

Cached mode replays results/replay.jsonl (built by scripts/make_replay.py from
the arm A test run) with no API calls and is the default. Live mode runs the
real locked pipeline on the test split in timestamp order; it needs the API
keys and is for local use only.

Cost figures are estimates from public list prices (bench/prices.json).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from bench.dev_eval import call_cost, load_prices
from signalfire.classify import RawResponse
from signalfire.data import load_split
from signalfire.display import display_text, is_specific
from signalfire.pipeline import Pipeline, clean

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
REPLAY_PATH = RESULTS / "replay.jsonl"
CONFIG_PATH = RESULTS / "config.json"
BENCHMARK_PATH = RESULTS / "benchmark.json"
SUMMARY_PATH = RESULTS / "summary.md"
ROUTING_PATH = RESULTS / "routing.json"
GENERALIZATION_PATH = RESULTS / "generalization.json"
SPEED_PATH = RESULTS / "speed.json"
DIST = ROOT / "web" / "dist"

app = FastAPI(title="SignalFire")


# --------------------------------------------------------------------------- helpers


def load_replay() -> list[dict[str, Any]]:
    if not REPLAY_PATH.exists():
        from scripts.make_replay import MissingDataError, ensure_replay

        try:
            ensure_replay()
        except MissingDataError as exc:
            raise FileNotFoundError(str(exc)) from exc
    return [
        json.loads(line)
        for line in REPLAY_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class Counters:
    """Running counters for the ``counter`` events, computed over the prefix of
    messages emitted so far (so on-screen numbers converge to the benchmark)."""

    def __init__(self) -> None:
        self.messages_in = 0
        self.cards = 0
        self.escalated = 0
        self.latencies: list[float] = []
        self.cost = 0.0
        self.model_calls: Counter[str] = Counter()
        self.started = time.perf_counter()
        self.msg_times: deque[float] = deque()

    def stamp(self) -> None:
        now = time.perf_counter()
        self.msg_times.append(now)
        while self.msg_times and self.msg_times[0] < now - 2.0:
            self.msg_times.popleft()

    def note_message(
        self,
        *,
        records: list[dict[str, Any]],
        latency_ms: float,
        escalated: bool,
        cost_usd: float,
    ) -> None:
        self.messages_in += 1
        self.latencies.append(latency_ms or 0.0)
        self.escalated += int(escalated)
        self.cost += cost_usd
        for r in records:
            self.model_calls[r["model"]] += 1

    def snapshot(self) -> dict[str, Any]:
        n = self.messages_in
        lat = sorted(self.latencies)

        def pct(values: list[float], q: float) -> float:
            if not values:
                return 0.0
            idx = q * (len(values) - 1)
            low, high = int(idx), min(int(idx) + 1, len(values) - 1)
            frac = idx - low
            return values[low] * (1 - frac) + values[high] * frac

        claude_calls = sum(v for k, v in self.model_calls.items() if k.startswith("claude"))
        open_calls = sum(self.model_calls.values()) - claude_calls
        now = time.perf_counter()
        if n == 0:
            rate = 0.0
        elif now - self.started < 1.5:
            rate = n / max(now - self.started, 1e-6)
        else:
            rate = float(sum(1 for t in self.msg_times if t >= now - 1.0))
        return {
            "messages_in": n,
            "msgs_per_sec": rate,
            "p50_flag_ms": pct(lat, 0.5),
            "p95_flag_ms": pct(lat, 0.95),
            "cards": self.cards,
            "board_share": self.cards / n if n else 0.0,
            "escalation_share": self.escalated / n if n else 0.0,
            "model_split": {
                "open": open_calls,
                "claude": claude_calls,
                "by_model": dict(self.model_calls.most_common()),
            },
            "est_cost_usd": self.cost,
        }


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _with_call(answer: dict[str, Any] | None, record: dict[str, Any]) -> dict[str, Any] | None:
    if answer is None:
        return None
    return {
        **answer,
        "model": record["model"],
        "effort": record["effort"],
        "latency_ms": record["latency_ms"],
        "input_tokens": record.get("input_tokens", 0),
        "output_tokens": record.get("output_tokens", 0),
        "cached_tokens": record.get("cached_tokens", 0),
    }


def card_payload(rec: dict[str, Any]) -> dict[str, Any]:
    """Card event payload from a replay record (or an equivalent live dict)."""
    records = rec["records"]
    claude_reviewed = rec.get("claude_review") is not None
    if rec.get("model_error") is not None:
        model = "none"
    elif claude_reviewed:
        model = records[-1]["model"]
    elif rec.get("second") is not None:
        model = records[1]["model"] if len(records) > 1 else records[-1]["model"]
    else:
        model = records[0]["model"]
    final = rec["final"]
    first_record = next((r for r in records if r["effort"] == "low"), None)
    second_record = next((r for r in records if r["effort"] == "high"), None)
    review_record = next((r for r in records if r["effort"] == "review"), None)
    return {
        "id": rec["id"],
        "text": rec["text"],
        "display_text": rec.get("display_text") or display_text(rec["text"]),
        "true_label": rec.get("true_label"),
        "true_priority": rec.get("true_priority"),
        "timestamp": rec["timestamp"],
        "lane": rec["lane"],
        "priority": rec.get("priority"),
        "need": final.get("need"),
        "place": final.get("place"),
        "people_count": final.get("people_count"),
        "contact": final.get("contact"),
        "reason": final.get("reason", ""),
        "model": model,
        "escalated": rec.get("escalated", False),
        "claude_reviewed": claude_reviewed,
        "model_error": rec.get("model_error"),
        "latency_ms": rec.get("latency_ms", 0.0),
        "group_id": rec.get("group_id"),
        "group_count": rec.get("group_count", 1),
        "path": {
            "first": _with_call(rec["first"], first_record) if first_record else None,
            "safety_net_triggers": rec.get("safety_net_triggers", []),
            "escalate_reasons": rec.get("escalate_reasons", []),
            "escalated": rec.get("escalated", False),
            "second": _with_call(rec.get("second"), second_record) if second_record else None,
            "claude_review": _with_call(rec.get("claude_review"), review_record) if review_record else None,
            "final": {
                **final,
                "lane": rec["lane"],
                "priority": rec.get("priority"),
                "route": rec["route"],
            },
            "route": rec["route"],
            "records": records,
        },
    }


def outcome_to_replay_record(outcome, prices: dict[str, Any]) -> dict[str, Any]:
    """Replay-shaped dict for live mode, from a PipelineOutcome."""
    records = [
        r.model_dump()
        for r in (outcome.first_record, outcome.second_record, outcome.review_record)
        if r is not None and r.model != "none"
    ]
    cost = sum(call_cost(RawResponse(content="", **r), prices) or 0.0 for r in records)
    return {
        "id": outcome.id,
        "text": outcome.text,
        "display_text": display_text(outcome.text),
        "timestamp": "",
        "route": outcome.route,
        "lane": outcome.lane,
        "priority": outcome.final.priority,
        "first": outcome.first.model_dump(),
        "safety_net_triggers": outcome.safety_net_triggers,
        "escalate_reasons": outcome.escalate_reasons,
        "escalated": outcome.escalated,
        "second": outcome.second.model_dump() if outcome.second is not None else None,
        "claude_review": outcome.review.model_dump() if outcome.review else None,
        "final": outcome.final.model_dump(),
        "model_error": outcome.model_error,
        "records": records,
        "latency_ms": outcome.latency_ms,
        "cost_usd": cost,
        "group_id": None,
        "group_count": 1,
    }


# --------------------------------------------------------------------------- endpoints


def specific_stats() -> dict[str, Any] | None:
    """Specific-vs-general urgency stats computed from the replay data."""
    try:
        replay = load_replay()
    except FileNotFoundError:
        return None
    board = [r for r in replay if r.get("route") == "board"]
    if not board:
        return None
    specific = [r for r in board if is_specific(r["final"])]
    specific_urgent = sum(1 for r in specific if r.get("true_priority") == "P1")
    board_urgent = sum(1 for r in board if r.get("true_priority") == "P1")
    return {
        "specific_total": len(specific),
        "specific_urgent": specific_urgent,
        "specific_share": specific_urgent / len(specific) if specific else 0.0,
        "board_total": len(board),
        "board_urgent": board_urgent,
        "board_share": board_urgent / len(board) if board else 0.0,
    }


@app.get("/api/quiz")
def api_quiz() -> JSONResponse:
    from signalfire.quiz import build_quiz

    try:
        return JSONResponse(build_quiz())
    except FileNotFoundError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=503)


@app.get("/api/summary")
def api_summary() -> JSONResponse:
    benchmark = (
        json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
        if BENCHMARK_PATH.exists()
        else None
    )
    summary_md = (
        SUMMARY_PATH.read_text(encoding="utf-8") if SUMMARY_PATH.exists() else ""
    )
    config = (
        json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if CONFIG_PATH.exists()
        else None
    )
    def load_optional(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    return JSONResponse({
        "benchmark": benchmark,
        "summary_md": summary_md,
        "config": config,
        "specific_stats": specific_stats(),
        "routing": load_optional(ROUTING_PATH),
        "generalization": load_optional(GENERALIZATION_PATH),
        "speed": load_optional(SPEED_PATH),
    })


async def cached_stream(rate: float) -> AsyncIterator[str]:
    replay = load_replay()
    counters = Counters()
    period = 1.0 / rate if rate > 0 else 0.0
    for rec in replay:
        if period:
            await asyncio.sleep(period)
        counters.stamp()
        counters.note_message(
            records=rec["records"],
            latency_ms=rec["latency_ms"],
            escalated=rec["escalated"],
            cost_usd=rec["cost_usd"],
        )
        yield sse("message", {
            "id": rec["id"], "text": rec["text"],
            "display_text": rec.get("display_text") or display_text(rec["text"]),
            "true_label": rec.get("true_label"), "true_priority": rec.get("true_priority"),
            "timestamp": rec["timestamp"],
        })
        if rec["route"] == "board":
            counters.cards += 1
            yield sse("card", card_payload(rec))
        yield sse("counter", counters.snapshot())
    yield sse("counter", counters.snapshot())
    yield sse("done", {"messages_in": counters.messages_in, "cards": counters.cards})


async def live_stream(rate: float) -> AsyncIterator[str]:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    prices = load_prices()
    messages = [m for m in load_split("test") if m.priority is not None]
    counters = Counters()
    period = 1.0 / rate if rate > 0 else 0.0
    async with Pipeline(
        threshold=float(config["threshold"]),
        rule=config["routing_rule"],
        use_reviewer=bool(config.get("claude_reviewer", True)),
    ) as pipeline:
        for m in messages:
            if period:
                await asyncio.sleep(period)
            counters.stamp()
            yield sse("message", {
                "id": m.tweet_id, "text": clean(m.text),
                "display_text": display_text(clean(m.text)),
                "true_label": m.label, "true_priority": m.priority,
                "timestamp": m.timestamp.isoformat(),
            })
            outcome = await pipeline.process(m.tweet_id, m.text)
            rec = outcome_to_replay_record(outcome, prices)
            rec["timestamp"] = m.timestamp.isoformat()
            rec["true_label"], rec["true_priority"] = m.label, m.priority
            counters.note_message(
                records=rec["records"],
                latency_ms=rec["latency_ms"],
                escalated=rec["escalated"],
                cost_usd=rec["cost_usd"],
            )
            if outcome.route == "board":
                counters.cards += 1
                yield sse("card", card_payload(rec))
            yield sse("counter", counters.snapshot())
    yield sse("counter", counters.snapshot())
    yield sse("done", {"messages_in": counters.messages_in, "cards": counters.cards})


@app.get("/stream")
def stream(
    mode: Literal["cached", "live"] = "cached",
    rate: float = Query(default=20.0, ge=0.0, le=500.0),
) -> StreamingResponse:
    if mode == "cached":
        gen = cached_stream(rate)
    else:
        gen = live_stream(rate)
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# Serve the built frontend (web/dist) at / when it exists.
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(DIST / "index.html")

    @app.get("/you-vs-signalfire.html")
    def you_vs() -> FileResponse:
        return FileResponse(DIST / "you-vs-signalfire.html")

    @app.get("/try.html")
    def try_post() -> FileResponse:
        return FileResponse(DIST / "try.html")
else:  # pragma: no cover - dev mode uses the Vite dev server proxy
    @app.get("/")
    def index() -> JSONResponse:
        return JSONResponse(
            {
                "detail": "frontend not built; run `make demo` (or cd web && npm run build)"
            },
            status_code=503,
        )
