"""Generalization run: the locked pipeline (arm A) and DeepSeek alone (arm C)
on another HumAID disaster event's whole test split.

    python bench/generalize.py --event cyclone_idai_2019

No tuning, no prompt changes, no new few-shot examples: the same locked
configuration (results/config.json: prompt cat-v2, threshold 0.6, routing rule
(a), Claude reviewer on) and the same pricing (bench/prices.json) as Kerala.

Raw responses are cached in results/generalization_cache.jsonl and per-message
records in results/runs/<event>_{A,C}.jsonl; both contain dataset text and are
git-ignored. Aggregate metrics go to results/generalization.json (committed).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.dev_eval import load_prices  # noqa: E402
from bench.run import (  # noqa: E402
    PINNED_MODEL,
    ROUTING_RULE,
    THRESHOLD,
    BenchCache,
    CachedClaudeReviewer,
    CachedFireworksClassifier,
    arm_metrics,
    outcome_to_record,
    print_summary,
)
from signalfire.classify import (  # noqa: E402
    ClassificationError,
    FireworksClassifier,
    parse_result,
)
from signalfire.data import Message, load_split  # noqa: E402
from signalfire.pipeline import (  # noqa: E402
    NEEDS_HUMAN_CHECK_LANE,
    Pipeline,
    PipelineOutcome,
    clean,
    route,
)

CACHE_PATH = ROOT / "results" / "generalization_cache.jsonl"
RUNS_DIR = ROOT / "results" / "runs"
OUT_PATH = ROOT / "results" / "generalization.json"
CONFIG_PATH = ROOT / "results" / "config.json"


async def run_pipeline_arm(
    messages: list[Message], cache: BenchCache, args: argparse.Namespace
) -> list[PipelineOutcome]:
    classifier = CachedFireworksClassifier(cache, max_concurrency=args.concurrency)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("arm A needs ANTHROPIC_API_KEY for the Claude reviewer")
    reviewer = CachedClaudeReviewer(cache, max_concurrency=args.review_concurrency)
    async with Pipeline(
        classifier=classifier,
        reviewer=reviewer,
        threshold=THRESHOLD,
        rule=ROUTING_RULE,
        use_reviewer=True,
    ) as pipeline:
        async def one(message: Message) -> PipelineOutcome:
            return await pipeline.process(message.tweet_id, message.text)

        return list(await asyncio.gather(*(one(m) for m in messages)))


async def run_arm_c(
    messages: list[Message], cache: BenchCache, args: argparse.Namespace
) -> tuple[list[dict[str, Any]], str | None]:
    """Pinned deepseek-v4p1-flash-1214-ultrafast, one pass, no escalation."""
    async with FireworksClassifier(model=PINNED_MODEL) as probe:
        try:
            await probe.call_raw("Need drinking water in Beira", effort="low", arm="C")
        except ClassificationError as exc:
            reason = f"pinned model probe failed: {exc}"
            print(f"arm C: skipping ({reason})")
            return [], reason
    print("arm C: probe OK, running one-pass classification")

    classifier = CachedFireworksClassifier(
        cache, model=PINNED_MODEL, max_concurrency=args.concurrency
    )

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
        return list(await asyncio.gather(*(one(m) for m in messages))), None


def write_runs(event: str, arm: str, records: list[dict[str, Any]]) -> None:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNS_DIR / f"{event}_{arm}.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


async def async_main(args: argparse.Namespace) -> None:
    event = args.event
    messages = [m for m in load_split(args.split, event=event) if m.priority is not None]
    print(f"{event} {args.split}: {len(messages)} scored messages, "
          f"{sum(1 for m in messages if m.priority == 'P1')} true P1")
    cache = BenchCache(CACHE_PATH)
    prices = load_prices()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    by_id = {m.tweet_id: m for m in messages}

    outcomes = await run_pipeline_arm(messages, cache, args)
    a_records = [outcome_to_record(o) for o in outcomes]
    for r in a_records:
        m = by_id[r["id"]]
        r["true_label"], r["true_priority"] = m.label, m.priority
    write_runs(event, "A", a_records)

    c_records, skip_reason = await run_arm_c(messages, cache, args)
    arms: dict[str, dict[str, Any]] = {"A": arm_metrics(a_records, prices)}
    if skip_reason:
        arms["C"] = {"skipped": True, "reason": skip_reason}
    else:
        write_runs(event, "C", c_records)
        arms["C"] = arm_metrics(c_records, prices)

    # Reviewer summary: what the Claude reviewer changed relative to the
    # pre-review answer (escalated second pass if present, else first pass).
    changed = fixed = lost = 0
    for outcome, rec in zip(outcomes, a_records):
        if outcome.review is None:
            continue
        pre = outcome.second if (outcome.escalated and outcome.second is not None) else outcome.first
        if outcome.review.category == pre.category:
            continue
        changed += 1
        true_p1 = rec["true_priority"] == "P1"
        pre_p1 = pre.priority == "P1"
        rev_p1 = outcome.review.priority == "P1"
        if true_p1 and rev_p1 and not pre_p1:
            fixed += 1
        if true_p1 and pre_p1 and not rev_p1:
            lost += 1
    arms["A"]["reviewer"] = {
        "calls": arms["A"]["claude_calls"],
        "cost_usd": arms["A"]["claude_cost_usd"],
        "changed_category": changed,
        "p1_fixed": fixed,
        "p1_lost": lost,
    }

    notes = [
        "Cost figures are estimates from public list prices (bench/prices.json).",
        "Single-pass arm C is routed with locked rule (a) at threshold 0.6.",
        "Locked configuration from results/config.json; no tuning, no prompt changes, no new few-shot examples.",
        "Per-message outputs in results/runs/<event>_{A,C}.jsonl are git-ignored (dataset text).",
    ]
    if "C" in arms and not arms["C"].get("skipped"):
        other = {k: v for k, v in arms["C"]["models"].items() if k != PINNED_MODEL}
        if other:
            notes.append(
                f"Arm C pinned {PINNED_MODEL}, but the Fireworks response 'model' field "
                f"reported other serving models on some calls: {other}."
            )

    out = {
        "event": event,
        "split": args.split,
        "n": len(messages),
        "p1_true": sum(1 for m in messages if m.priority == "P1"),
        "config": config,
        "arms": arms,
        "notes": notes,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT_PATH}")
    print_summary(arms)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", default="cyclone_idai_2019")
    parser.add_argument("--split", default="test")
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--review-concurrency", type=int, default=4)
    args = parser.parse_args()
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
