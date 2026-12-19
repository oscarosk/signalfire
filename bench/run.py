"""Benchmark runner: SignalFire (A), no-reviewer ablation (D), Claude-only (B)
and pinned deepseek-only (C) on one split (default: Kerala test).

    python bench/run.py --split test --arms A,B,C,D

Locked configuration (results/config.json): prompt cat-v2, threshold 0.6,
routing rule (a), Claude reviewer on. The test split is run once, no tuning.

Every raw model response is cached in results/bench_cache.jsonl (git-ignored),
keyed per message and stage, so an interrupted run resumes without repeating
API calls. A call that fails after retries is cached as an error and re-raised
into the pipeline's fail-safe path, so arms A and D stay consistent on resume.

Cost figures are estimates from public list prices (bench/prices.json).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import random
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import anthropic  # noqa: E402

from bench.dev_eval import call_cost, load_prices  # noqa: E402
from signalfire.classify import (  # noqa: E402
    PROMPT_VERSION,
    ClassificationError,
    ClaudeReviewer,
    FireworksClassifier,
    RawResponse,
    parse_result,
)
from signalfire.data import LABEL_MAP, Message, load_split  # noqa: E402
from signalfire.pipeline import (  # noqa: E402
    NEEDS_HUMAN_CHECK_LANE,
    Pipeline,
    PipelineOutcome,
    clean,
    route,
)

CACHE_PATH = ROOT / "results" / "bench_cache.jsonl"
RUNS_DIR = ROOT / "results" / "runs"
BENCHMARK_PATH = ROOT / "results" / "benchmark.json"
CONFIG_PATH = ROOT / "results" / "config.json"
BATCH_STATE_PATH = RUNS_DIR / "b_batch_state.json"

THRESHOLD = 0.6
ROUTING_RULE = "a"
CLAUDE_MODEL = "claude-sonnet-5-5"
PINNED_MODEL = "deepseek-v4p1-flash-1214-ultrafast"

# Measured on the cat-v2 dev run (results/dev_eval.json): one Claude Sonnet 5.5
# call is ~204 uncached + ~4,238 cached input tokens and ~125 output tokens.
B_AVG_UNCACHED_IN = 204
B_AVG_CACHED_IN = 4238
B_AVG_OUT = 125
B_BUDGET_USD = 4.0


# --------------------------------------------------------------------------- cache


class BenchCache:
    """Disk-backed cache of raw responses and errors, keyed (stage, id)."""

    def __init__(self, path: Path = CACHE_PATH) -> None:
        self.path = path
        self.data: dict[tuple[str, str], RawResponse | str] = {}
        self.lock = asyncio.Lock()
        if path.exists():
            with path.open(encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # torn last line from an interrupted run
                    if entry.get("prompt_version") != PROMPT_VERSION:
                        continue
                    key = (entry["stage"], entry["key"])
                    if "error" in entry:
                        self.data[key] = entry["error"]
                    else:
                        self.data[key] = RawResponse(
                            model=entry["model"],
                            content=entry["content"],
                            latency_ms=entry["latency_ms"],
                            input_tokens=entry["input_tokens"],
                            output_tokens=entry["output_tokens"],
                            effort=entry["effort"],
                            arm=entry.get("arm", "A"),
                            cached_tokens=entry.get("cached_tokens", 0),
                            cache_write_tokens=entry.get("cache_write_tokens", 0),
                        )

    def has(self, stage: str, key: str) -> bool:
        return (stage, key) in self.data

    async def _append(self, stage: str, key: str, entry: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        async with self.lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                fh.flush()

    async def put(self, stage: str, key: str, raw: RawResponse) -> None:
        self.data[(stage, key)] = raw
        await self._append(stage, key, {
            "stage": stage, "key": key, "prompt_version": PROMPT_VERSION,
            **raw.model_dump(),
        })

    async def put_error(self, stage: str, key: str, error: str) -> None:
        self.data[(stage, key)] = error
        await self._append(stage, key, {
            "stage": stage, "key": key, "prompt_version": PROMPT_VERSION,
            "error": error[:500],
        })

    async def fetch(
        self, stage: str, key: str, factory: Callable[[], Any]
    ) -> RawResponse:
        """Return the cached response, or run ``factory`` and cache it.

        Cached errors are re-raised immediately so the fail-safe path treats
        them exactly like a fresh failure (and arms stay consistent on resume).
        """
        entry = self.data.get((stage, key))
        if isinstance(entry, RawResponse):
            return entry
        if isinstance(entry, str):
            raise ClassificationError(f"cached error: {entry}")
        try:
            raw = await factory()
        except Exception as exc:
            await self.put_error(stage, key, str(exc))
            raise
        await self.put(stage, key, raw)
        return raw


def text_key(text: str) -> str:
    """Cache key for a pipeline-stage call: hash of the cleaned text.

    Identical texts (exact duplicates) share one model call, which also dedupes
    work; a cache hit replays the recorded latency.
    """
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


class CachedFireworksClassifier(FireworksClassifier):
    """Fireworks classifier that reads/writes the benchmark cache."""

    def __init__(self, cache: BenchCache, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.cache = cache

    async def call_raw(self, text, *, effort="low", previous=None, arm="A") -> RawResponse:
        stage = "second" if previous is not None else "first"
        key = text_key(text)
        return await self.cache.fetch(
            stage, key,
            lambda: FireworksClassifier.call_raw(
                self, text, effort=effort, previous=previous, arm=arm
            ),
        )


class CachedClaudeReviewer(ClaudeReviewer):
    """Claude reviewer that reads/writes the benchmark cache."""

    def __init__(self, cache: BenchCache, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.cache = cache

    async def call_raw(self, text, *, arm="A") -> RawResponse:
        key = text_key(text)
        return await self.cache.fetch(
            "review", key,
            lambda: ClaudeReviewer.call_raw(self, text, arm=arm),
        )


# --------------------------------------------------------------------------- arms A/D


async def run_pipeline_arm(
    messages: list[Message], cache: BenchCache, args: argparse.Namespace, *, use_reviewer: bool
) -> list[PipelineOutcome]:
    classifier = CachedFireworksClassifier(cache, max_concurrency=args.concurrency)
    reviewer = None
    if use_reviewer:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise SystemExit("arm A needs ANTHROPIC_API_KEY for the Claude reviewer")
        reviewer = CachedClaudeReviewer(cache, max_concurrency=args.review_concurrency)
    outcomes: list[PipelineOutcome] = []
    async with Pipeline(
        classifier=classifier,
        reviewer=reviewer,
        threshold=THRESHOLD,
        rule=ROUTING_RULE,
        use_reviewer=use_reviewer,
    ) as pipeline:
        async def one(message: Message) -> PipelineOutcome:
            return await pipeline.process(message.tweet_id, message.text)

        outcomes = list(await asyncio.gather(*(one(m) for m in messages)))
    return outcomes


# --------------------------------------------------------------------------- arm B


def estimate_arm_b(n: int, prices: dict[str, dict[str, float]]) -> dict[str, float]:
    price = prices[CLAUDE_MODEL]
    worst = (  # no cache hits: everything billed at the full input rate
        n * ((B_AVG_UNCACHED_IN + B_AVG_CACHED_IN) * price["input"] + B_AVG_OUT * price["output"]) / 1e6
    )
    best = (  # every call hits the warm prefix cache
        n * (B_AVG_UNCACHED_IN * price["input"] + B_AVG_CACHED_IN * price["cache_read"]
             + B_AVG_OUT * price["output"]) / 1e6
    )
    return {"worst_case_usd": worst, "with_prompt_caching_usd": best}


async def run_arm_b(
    messages: list[Message], cache: BenchCache, args: argparse.Namespace,
    prices: dict[str, dict[str, float]]
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Claude Sonnet 5.5 on every message via the Message Batches API.

    Returns (per-message records, sample info or None). Per-request latency is
    not available from the Batches API; time to flag is the batch turnaround.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("arm B needs ANTHROPIC_API_KEY")

    estimate = estimate_arm_b(len(messages), prices)
    print(
        f"arm B estimate for {len(messages)} messages: ${estimate['worst_case_usd']:.2f} "
        f"(worst case, no cache hits) to ${estimate['with_prompt_caching_usd']:.2f} "
        f"(prompt caching); budget ${B_BUDGET_USD:.2f}"
    )
    sample_info: dict[str, Any] | None = None
    chosen = messages
    if estimate["worst_case_usd"] > B_BUDGET_USD:
        chosen = sorted(random.Random(args.sample_seed).sample(messages, args.sample_size),
                        key=lambda m: m.tweet_id)
        sample_info = {
            "sampled": True, "size": len(chosen), "seed": args.sample_seed,
            "reason": f"estimated cost ${estimate['worst_case_usd']:.2f} above ${B_BUDGET_USD:.2f} budget",
        }
        print(
            f"arm B: estimate above ${B_BUDGET_USD:.2f}, running on a fixed random sample of "
            f"{len(chosen)} test messages (seed {args.sample_seed}); "
            f"sample estimate ${estimate_arm_b(len(chosen), prices)['worst_case_usd']:.2f} worst case"
        )
    else:
        print("arm B: estimate within budget, running on all messages")

    client = anthropic.AsyncAnthropic(
        api_key=os.environ["ANTHROPIC_API_KEY"], base_url=ClaudeReviewer.BASE_URL
    )
    reviewer = ClaudeReviewer()
    try:
        missing = [m for m in chosen if not cache.has("b_claude", m.tweet_id)]
        batch_wall_ms = None
        if missing:
            requests = []
            for m in missing:
                system, msgs = reviewer.build_request(clean(m.text))
                requests.append({
                    "custom_id": m.tweet_id,
                    "params": {
                        "model": CLAUDE_MODEL,
                        "max_tokens": reviewer.max_tokens,
                        "system": system,
                        "messages": msgs,
                    },
                })
            batch = await resume_or_create_batch(client, requests)
            print(f"arm B: batch {batch.id} ({len(requests)} requests), polling...")
            batch_wall_ms = await poll_batch(client, batch.id)
            print(f"arm B: batch ended, wall time {batch_wall_ms / 1000:.0f}s; collecting results")
            save_batch_wall(batch_wall_ms)
            await collect_batch_results(client, batch.id, cache)
        else:
            batch_wall_ms = load_batch_wall()
            print("arm B: all responses already cached"
                  + (f" (batch turnaround {batch_wall_ms / 1000:.0f}s)" if batch_wall_ms else ""))

        records = []
        for m in chosen:
            text = clean(m.text)
            entry = cache.data.get(("b_claude", m.tweet_id))
            if isinstance(entry, str):
                records.append({
                    "id": m.tweet_id, "text": text, "true_label": m.label,
                    "true_priority": m.priority, "route": "board",
                    "lane": NEEDS_HUMAN_CHECK_LANE, "model_error": f"cached error: {entry}",
                    "final": None, "records": [], "latency_ms": batch_wall_ms or 0.0,
                })
                continue
            if entry is None:
                raise SystemExit(f"arm B: no cached response for {m.tweet_id}; rerun")
            result = parse_result(entry.content)
            records.append({
                "id": m.tweet_id, "text": text, "true_label": m.label,
                "true_priority": m.priority,
                "route": route(result, THRESHOLD, rule=ROUTING_RULE, safety_net_fired=False),
                "lane": result.lane, "model_error": None,
                "final": result.model_dump(), "records": [entry.record().model_dump()],
                "latency_ms": batch_wall_ms or entry.latency_ms,
            })
        return records, sample_info
    finally:
        await reviewer.aclose()
        await client.close()


async def resume_or_create_batch(
    client: anthropic.AsyncAnthropic, requests: list[dict[str, Any]]
) -> Any:
    """Resume a still-live batch recorded in the state file, else create one."""
    if BATCH_STATE_PATH.exists():
        state = json.loads(BATCH_STATE_PATH.read_text(encoding="utf-8"))
        batch_id = state.get("batch_id")
        if batch_id and state.get("created_for") == PROMPT_VERSION:
            try:
                batch = await client.messages.batches.retrieve(batch_id)
            except anthropic.APIError:
                batch = None
            if batch is not None and batch.processing_status == "in_progress":
                print(f"arm B: resuming batch {batch_id}")
                return batch
    batch = await client.messages.batches.create(requests=requests)
    BATCH_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    BATCH_STATE_PATH.write_text(
        json.dumps({"batch_id": batch.id, "created_for": PROMPT_VERSION}), encoding="utf-8"
    )
    return batch


def save_batch_wall(wall_ms: float) -> None:
    """Persist the measured batch turnaround so a cached rerun keeps its timing."""
    state = {}
    if BATCH_STATE_PATH.exists():
        state = json.loads(BATCH_STATE_PATH.read_text(encoding="utf-8"))
    state["wall_ms"] = wall_ms
    BATCH_STATE_PATH.write_text(json.dumps(state), encoding="utf-8")


def load_batch_wall() -> float | None:
    if not BATCH_STATE_PATH.exists():
        return None
    state = json.loads(BATCH_STATE_PATH.read_text(encoding="utf-8"))
    if state.get("created_for") != PROMPT_VERSION:
        return None
    return state.get("wall_ms")


async def poll_batch(client: anthropic.AsyncAnthropic, batch_id: str, timeout_s: float = 5400.0) -> float:
    """Poll until the batch ends; returns wall time in ms."""
    started = time.perf_counter()
    while True:
        batch = await client.messages.batches.retrieve(batch_id)
        if batch.processing_status == "ended":
            return (time.perf_counter() - started) * 1000
        if batch.processing_status in ("failed", "expired", "canceled"):
            raise SystemExit(f"arm B: batch {batch_id} status {batch.processing_status}")
        if time.perf_counter() - started > timeout_s:
            raise SystemExit(
                f"arm B: batch {batch_id} still {batch.processing_status} after {timeout_s/60:.0f} min; "
                "rerun to resume"
            )
        await asyncio.sleep(30)


async def collect_batch_results(
    client: anthropic.AsyncAnthropic, batch_id: str, cache: BenchCache
) -> None:
    outcomes = Counter()
    decoder = await client.messages.batches.results(batch_id)
    try:
        async for result in decoder:
            outcomes[result.result.type] += 1
            if result.result.type != "succeeded":
                await cache.put_error(
                    "b_claude", result.custom_id, f"batch result {result.result.type}"
                )
                continue
            message = result.result.message
            content = "".join(
                getattr(block, "text", "")
                for block in message.content
                if getattr(block, "type", "") == "text"
            )
            usage = message.usage
            raw = RawResponse(
                model=message.model,
                content=content,
                latency_ms=0.0,  # the Batches API reports no per-request latency
                input_tokens=int(usage.input_tokens or 0),
                output_tokens=int(usage.output_tokens or 0),
                effort="batch",
                arm="B",
                cached_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
                cache_write_tokens=int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
            )
            await cache.put("b_claude", result.custom_id, raw)
    finally:
        await decoder.close()
    print(f"arm B: batch results: {dict(outcomes)}")


# --------------------------------------------------------------------------- arm C


async def run_arm_c(
    messages: list[Message], cache: BenchCache, args: argparse.Namespace
) -> tuple[list[dict[str, Any]], str | None]:
    """Pinned deepseek-v4p1-flash-1214-ultrafast, one pass, no escalation."""
    async with FireworksClassifier(model=PINNED_MODEL) as probe:
        try:
            await probe.call_raw("Need drinking water in Aluva", effort="low", arm="C")
        except ClassificationError as exc:
            reason = f"pinned model probe failed: {exc}"
            print(f"arm C: skipping ({reason})")
            return [], reason
    print("arm C: probe OK, running one-pass classification")

    classifier = CachedFireworksClassifier(
        cache, model=PINNED_MODEL, max_concurrency=args.concurrency
    )
    # Key arm C by tweet id so it never collides with the pipeline stages.
    async def one(message: Message) -> dict[str, Any]:
        text = clean(message.text)
        try:
            raw = await cache.fetch(
                "c_deepseek", message.tweet_id,
                lambda: classifier.call_raw(text, effort="low", arm="C"),
            )
            result = parse_result(raw.content)
            return {
                "id": message.tweet_id, "text": text, "true_label": message.label,
                "true_priority": message.priority,
                "route": route(result, THRESHOLD, rule=ROUTING_RULE, safety_net_fired=False),
                "lane": result.lane, "model_error": None,
                "final": result.model_dump(), "records": [raw.record().model_dump()],
                "latency_ms": raw.latency_ms,
            }
        except Exception as exc:
            return {
                "id": message.tweet_id, "text": text, "true_label": message.label,
                "true_priority": message.priority, "route": "board",
                "lane": NEEDS_HUMAN_CHECK_LANE, "model_error": str(exc),
                "final": None, "records": [], "latency_ms": 0.0,
            }

    async with classifier:
        records = list(await asyncio.gather(*(one(m) for m in messages)))
    return records, None


# --------------------------------------------------------------------------- metrics


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    idx = (pct / 100) * (len(ordered) - 1)
    low = int(idx)
    high = min(low + 1, len(ordered) - 1)
    frac = idx - low
    return ordered[low] * (1 - frac) + ordered[high] * frac


def used_records(entry: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in entry["records"] if r.get("model") != "none"]


def arm_metrics(records: list[dict[str, Any]], prices: dict[str, dict[str, float]]) -> dict[str, Any]:
    n = len(records)
    p1_true = sum(1 for r in records if r["true_priority"] == "P1")
    tp = fp = fn = 0
    board = 0
    board_tp = 0
    model_errors = 0
    models: Counter[str] = Counter()
    claude_calls = 0
    claude_cost = 0.0
    claude_messages = 0
    cost = 0.0
    unpriced = 0
    cached_tokens = 0
    input_tokens = 0
    output_tokens = 0
    latencies = []
    for r in records:
        true_p1 = r["true_priority"] == "P1"
        errored = r["model_error"] is not None
        if errored:
            model_errors += 1
        pred_p1 = (
            (not errored)
            and r["final"] is not None
            and LABEL_MAP[r["final"]["category"]][1] == "P1"
        )
        if true_p1 and pred_p1:
            tp += 1
        elif pred_p1:
            fp += 1
        elif true_p1:
            fn += 1
        if r["route"] == "board":
            board += 1
            if true_p1:
                board_tp += 1
        recs = used_records(r)
        if any(rec["model"].lower().startswith("claude") for rec in recs):
            claude_messages += 1
        for rec in recs:
            models[rec["model"]] += 1
            input_tokens += rec["input_tokens"]
            cached_tokens += rec["cached_tokens"]
            output_tokens += rec["output_tokens"]
            raw = RawResponse(content="", **rec)
            c = call_cost(raw, prices)
            if c is None:
                unpriced += 1
            else:
                cost += c
            if rec["model"].lower().startswith("claude"):
                claude_calls += 1
                claude_cost += c or 0.0
        latencies.append(r["latency_ms"] or 0.0)
    calls = sum(models.values())
    return {
        "n": n,
        "p1_true": p1_true,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "p1_recall": tp / p1_true if p1_true else float("nan"),
        "p1_precision": tp / (tp + fp) if tp + fp else float("nan"),
        "p1_on_board": board_tp,
        "p1_on_board_recall": board_tp / p1_true if p1_true else float("nan"),
        "board": board,
        "board_load": board / n if n else float("nan"),
        "model_errors": model_errors,
        "time_to_flag_ms_median": statistics.median(latencies) if latencies else float("nan"),
        "time_to_flag_ms_p95": percentile(latencies, 95),
        "calls": calls,
        "models": dict(models.most_common()),
        "claude_calls": claude_calls,
        "claude_call_share": claude_calls / calls if calls else float("nan"),
        "claude_message_share": claude_messages / n if n else float("nan"),
        "claude_cost_usd": claude_cost,
        "avg_input_tokens_per_call": (input_tokens + cached_tokens) / calls if calls else 0.0,
        "cached_tokens": cached_tokens,
        "est_cost_usd": cost,
        "est_cost_per_1k_usd": cost / n * 1000 if n else float("nan"),
        "unpriced_calls": unpriced,
    }


def reviewer_summary(a_records: list[dict[str, Any]], d_records: list[dict[str, Any]]) -> dict[str, Any]:
    """What the Claude reviewer stage changed in arm A relative to arm D."""
    d_by_id = {r["id"]: r for r in d_records}
    changed = fixed = lost = 0
    for a in a_records:
        d = d_by_id.get(a["id"])
        if d is None or a["final"] is None or d["final"] is None:
            continue
        if a["final"]["category"] == d["final"]["category"]:
            continue
        changed += 1
        a_p1 = LABEL_MAP[a["final"]["category"]][1] == "P1"
        d_p1 = LABEL_MAP[d["final"]["category"]][1] == "P1"
        if a["true_priority"] == "P1" and a_p1 and not d_p1:
            fixed += 1
        if a["true_priority"] == "P1" and d_p1 and not a_p1:
            lost += 1
    return {"changed_category": changed, "p1_fixed": fixed, "p1_lost": lost}


def outcome_to_record(outcome: PipelineOutcome) -> dict[str, Any]:
    recs = [outcome.first_record] + (
        [r for r in (outcome.second_record, outcome.review_record) if r is not None]
    )
    return {
        "id": outcome.id,
        "text": outcome.text,
        "true_label": None,  # filled by the caller, which knows the message
        "true_priority": None,
        "route": outcome.route,
        "lane": outcome.lane,
        "model_error": outcome.model_error,
        "final": outcome.final.model_dump(),
        "records": [r.model_dump() for r in recs],
        "latency_ms": outcome.latency_ms,
    }


# --------------------------------------------------------------------------- main


def write_runs(arm: str, records: list[dict[str, Any]]) -> None:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNS_DIR / f"{arm}.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def print_summary(arms: dict[str, dict[str, Any]]) -> None:
    print("\n=== SignalFire benchmark (Kerala test) ===")
    print("Cost figures are ESTIMATES from public list prices (bench/prices.json).")
    print("Locked config: cat-v2, threshold 0.6, routing rule (a), Claude reviewer on.\n")
    header = (
        f"{'arm':>4} {'n':>5} {'P1 recall':>15} {'P1 on board':>13} {'board load':>10} "
        f"{'P1 prec':>7} {'errs':>5} {'p50 ms':>8} {'p95 ms':>9} {'$/1k':>7} {'Claude':>7}"
    )
    print(header)
    for name in ("A", "D", "B", "C"):
        if name not in arms:
            continue
        m = arms[name]
        if m.get("skipped"):
            print(f"{name:>4}  SKIPPED: {m['reason']}")
            continue
        recall = f"{m['p1_recall']:.3f} ({m['tp']}/{m['p1_true']})"
        onboard = f"{m['p1_on_board_recall']:.3f} ({m['p1_on_board']}/{m['p1_true']})"
        print(
            f"{name:>4} {m['n']:>5} {recall:>15} {onboard:>13} {m['board_load']:>10.3f} "
            f"{m['p1_precision']:>7.3f} {m['model_errors']:>5} "
            f"{m['time_to_flag_ms_median']:>8.0f} {m['time_to_flag_ms_p95']:>9.0f} "
            f"{m['est_cost_per_1k_usd']:>7.3f} {m['claude_call_share']:>6.1%}"
        )


async def async_main(args: argparse.Namespace) -> None:
    messages = [m for m in load_split(args.split) if m.priority is not None]
    print(f"{args.split}: {len(messages)} scored messages, "
          f"{sum(1 for m in messages if m.priority == 'P1')} true P1")
    cache = BenchCache()
    prices = load_prices()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    arms_out: dict[str, dict[str, Any]] = {}

    by_id = {m.tweet_id: m for m in messages}
    records_by_arm: dict[str, list[dict[str, Any]]] = {}
    for arm in args.arms:
        if arm in ("A", "D"):
            outcomes = await run_pipeline_arm(
                messages, cache, args, use_reviewer=(arm == "A")
            )
            records = [outcome_to_record(o) for o in outcomes]
            for r in records:
                m = by_id[r["id"]]
                r["true_label"], r["true_priority"] = m.label, m.priority
            write_runs(arm, records)
            records_by_arm[arm] = records
            arms_out[arm] = arm_metrics(records, prices)
        elif arm == "B":
            records, sample_info = await run_arm_b(messages, cache, args, prices)
            write_runs("B", records)
            records_by_arm["B"] = records
            metrics = arm_metrics(records, prices)
            if sample_info:
                metrics["sample"] = sample_info
            metrics["timing_note"] = (
                "the Batches API reports no per-request latency; time to flag is batch turnaround"
            )
            arms_out["B"] = metrics
        elif arm == "C":
            records, skip_reason = await run_arm_c(messages, cache, args)
            if skip_reason:
                arms_out["C"] = {"skipped": True, "reason": skip_reason}
            else:
                write_runs("C", records)
                arms_out["C"] = arm_metrics(records, prices)
        else:
            raise SystemExit(f"unknown arm {arm!r}")
        m = arms_out[arm]
        done = "SKIPPED" if m.get("skipped") else (
            f"P1 recall {m['p1_recall']:.3f} ({m['tp']}/{m['p1_true']}), "
            f"cost ${m['est_cost_usd']:.2f}"
        )
        print(f"arm {arm} done: {done}")

    if {"A", "D"} <= arms_out.keys() and not (
        arms_out["A"].get("skipped") or arms_out["D"].get("skipped")
    ):
        summary = reviewer_summary(records_by_arm["A"], records_by_arm["D"])
        arms_out["A"]["reviewer"] = {
            "calls": arms_out["A"]["claude_calls"],
            "cost_usd": arms_out["A"]["claude_cost_usd"],
            **summary,
        }

    notes = [
        "Cost figures are estimates from public list prices (bench/prices.json).",
        "Single-pass arms (B, C) are routed with locked rule (a) at threshold 0.6.",
        "Model-error messages are routed to the board (needs_human_check) and counted in all metrics.",
        "Per-message outputs in results/runs/<arm>.jsonl are git-ignored (dataset text).",
    ]
    if "C" in arms_out and not arms_out["C"].get("skipped"):
        other = {k: v for k, v in arms_out["C"]["models"].items() if k != PINNED_MODEL}
        if other:
            notes.append(
                f"Arm C pinned {PINNED_MODEL}, but the Fireworks response 'model' field "
                f"reported other serving models on some calls: {other}."
            )

    benchmark = {
        "split": args.split,
        "event": "kerala_floods_2018",
        "n": len(messages),
        "p1_true": sum(1 for m in messages if m.priority == "P1"),
        "config": config,
        "arms": arms_out,
        "notes": notes,
    }
    BENCHMARK_PATH.write_text(json.dumps(benchmark, indent=2), encoding="utf-8")
    print(f"\nWrote {BENCHMARK_PATH}")
    print_summary(arms_out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="test")
    parser.add_argument("--arms", default="A,B,C,D")
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--review-concurrency", type=int, default=4)
    parser.add_argument("--sample-size", type=int, default=600)
    parser.add_argument("--sample-seed", type=int, default=42)
    args = parser.parse_args()
    args.arms = [a.strip().upper() for a in args.arms.split(",") if a.strip()]
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
