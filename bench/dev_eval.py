"""Evaluate the SignalFire pipeline on the dev split and tune the threshold.

Every raw model response (first pass, escalation pass and Claude reviewer pass,
for every message that could need it) is cached in results/dev_cache.jsonl, so
thresholds and routing rules can be re-scored with no new API calls:

    python bench/dev_eval.py                 # fills the cache, then scores
    python bench/dev_eval.py --no-api        # scores from the cache only

Cost figures are estimates from public list prices (bench/prices.json).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from signalfire.classify import (  # noqa: E402
    PROMPT_VERSION,
    ClaudeReviewer,
    FireworksClassifier,
    RawResponse,
    TriageResult,
    parse_result,
)
from signalfire.data import Message, load_split  # noqa: E402
from signalfire.pipeline import (  # noqa: E402
    clean,
    escalation_reasons,
    route,
    safety_net_triggers,
)

DEFAULT_THRESHOLDS = (0.6, 0.7, 0.8, 0.9)
CACHE_PATH = ROOT / "results" / "dev_cache.jsonl"
PRICES_PATH = ROOT / "bench" / "prices.json"
ROUTING_RULES = ("a", "b")


# --------------------------------------------------------------------------- cache


def load_cache(path: Path) -> dict[tuple[str, str], RawResponse]:
    cache: dict[tuple[str, str], RawResponse] = {}
    if not path.exists():
        return cache
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue  # tolerate a torn last line from an interrupted run
            if entry.get("prompt_version") != PROMPT_VERSION:
                continue
            key = (str(entry["tweet_id"]), entry["stage"])
            cache[key] = RawResponse(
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
    return cache


def append_cache(path: Path, tweet_id: str, stage: str, raw: RawResponse) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "tweet_id": tweet_id,
        "stage": stage,
        "prompt_version": PROMPT_VERSION,
        **raw.model_dump(),
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()


def review_could_be_used(first: TriageResult, second: TriageResult, triggers: list[str]) -> bool:
    """Threshold-independent superset of the Claude reviewer condition.

    The pipeline calls the reviewer when the final (post-escalation) category is
    not P1 and the safety net fired or possibly_urgent is true. The final answer
    depends on the threshold, so the cache fetches the reviewer answer whenever
    either pass could trigger it.
    """
    if first.priority == "P1" and second.priority == "P1":
        return False
    return bool(triggers or first.possibly_urgent or second.possibly_urgent)


def reviewer_needed(
    final: TriageResult, triggers: list[str]
) -> bool:
    """The pipeline's reviewer condition, applied to the final (pre-review) result."""
    return final.priority != "P1" and bool(triggers or final.possibly_urgent)


async def fill_cache(
    messages: list[Message],
    cache: dict[tuple[str, str], RawResponse],
    path: Path,
    concurrency: int,
    review_concurrency: int,
) -> int:
    """Fetch any missing first/second/review responses. Returns API calls made."""
    write_lock = asyncio.Lock()
    made = 0

    async with FireworksClassifier(max_concurrency=concurrency) as classifier:
        reviewer = (
            ClaudeReviewer(max_concurrency=review_concurrency)
            if os.environ.get("ANTHROPIC_API_KEY")
            else None
        )

        async def ensure(message: Message) -> None:
            nonlocal made
            tid = message.tweet_id
            text = clean(message.text)
            triggers = safety_net_triggers(text)
            first = cache.get((tid, "first"))
            if first is None:
                raw = await classifier.call_raw(text, effort="low", arm="A")
                async with write_lock:
                    cache[(tid, "first")] = raw
                    append_cache(path, tid, "first", raw)
                    made += 1
                first = raw
            second = cache.get((tid, "second"))
            if second is None:
                previous = parse_result(first.content)
                raw = await classifier.call_raw(
                    text, effort="high", previous=previous, arm="A"
                )
                async with write_lock:
                    cache[(tid, "second")] = raw
                    append_cache(path, tid, "second", raw)
                    made += 1
                second = raw
            if reviewer is None or (tid, "review") in cache:
                return
            first_result = parse_result(first.content)
            second_result = parse_result(second.content)
            if not review_could_be_used(first_result, second_result, triggers):
                return
            raw = await reviewer.call_raw(text, arm="A")
            async with write_lock:
                cache[(tid, "review")] = raw
                append_cache(path, tid, "review", raw)
                made += 1

        await asyncio.gather(*(ensure(m) for m in messages))
        if reviewer is not None:
            await reviewer.aclose()
    return made


# --------------------------------------------------------------------------- cost


def load_prices(path: Path = PRICES_PATH) -> dict[str, dict[str, float]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["models"]


def call_cost(raw: RawResponse, prices: dict[str, dict[str, float]]) -> float | None:
    """Estimated cost: full-price input, cache reads/writes when priced, output."""
    price = prices.get(raw.model)
    if price is None:
        return None
    input_rate = price["input"]
    cache_read_rate = price.get("cache_read", input_rate)
    cache_write_rate = price.get("cache_write", input_rate)
    return (
        raw.input_tokens * input_rate
        + raw.cached_tokens * cache_read_rate
        + raw.cache_write_tokens * cache_write_rate
        + raw.output_tokens * price["output"]
    ) / 1_000_000


# --------------------------------------------------------------------------- scoring


def score_threshold(
    messages: list[Message],
    cache: dict[tuple[str, str], RawResponse],
    threshold: float,
    prices: dict[str, dict[str, float]],
) -> dict[str, Any]:
    scored = [m for m in messages if m.priority is not None]  # drop excluded labels
    n = len(scored)

    tp = fp = fn = 0
    pre_tp = pre_fn = 0
    escalated_n = 0
    net_fired = 0
    net_true_p1 = 0
    escalated_true_p1 = 0
    board = {rule: 0 for rule in ROUTING_RULES}
    board_tp = {rule: 0 for rule in ROUTING_RULES}
    reviewer_calls = 0
    reviewer_p1_fixed = 0
    reviewer_changed = 0
    models: Counter[str] = Counter()
    claude_messages = 0
    cost = 0.0
    unpriced_calls = 0
    total_in = total_out = total_cached = total_cache_write = 0
    reviewer_cost = reviewer_in = reviewer_out = reviewer_cached = reviewer_write = 0
    avg_in_by_model: dict[str, list[int]] = {}
    for m in scored:
        first_raw = cache[(m.tweet_id, "first")]
        second_raw = cache[(m.tweet_id, "second")]
        first = parse_result(first_raw.content)
        second = parse_result(second_raw.content)
        triggers = safety_net_triggers(clean(m.text))
        reasons = escalation_reasons(first, triggers, threshold)
        escalated = bool(reasons)
        final = second if escalated else first

        true_p1 = m.priority == "P1"
        if true_p1 and final.priority == "P1":
            pre_tp += 1
        elif true_p1:
            pre_fn += 1

        used = [first_raw] + ([second_raw] if escalated else [])
        review_raw = None
        if reviewer_needed(final, triggers):
            review_raw = cache.get((m.tweet_id, "review"))
            if review_raw is not None:
                reviewed = parse_result(review_raw.content)
                used.append(review_raw)
                reviewer_calls += 1
                if reviewed.category != final.category:
                    reviewer_changed += 1
                if true_p1 and reviewed.priority == "P1":
                    reviewer_p1_fixed += 1
                final = reviewed

        pred_p1 = final.priority == "P1"
        if true_p1 and pred_p1:
            tp += 1
        elif pred_p1:
            fp += 1
        elif true_p1:
            fn += 1
        for rule in ROUTING_RULES:
            destination = route(final, threshold, rule=rule, safety_net_fired=bool(triggers))
            if destination == "board":
                board[rule] += 1
                if true_p1:
                    board_tp[rule] += 1
        if escalated:
            escalated_n += 1
        if triggers:
            net_fired += 1
        if true_p1 and triggers:
            net_true_p1 += 1
        if true_p1 and escalated:
            escalated_true_p1 += 1

        if any(r.model.lower().startswith("claude") for r in used):
            claude_messages += 1
        for r in used:
            models[r.model] += 1
            avg_in_by_model.setdefault(r.model, []).append(r.input_tokens + r.cached_tokens)
            total_in += r.input_tokens
            total_out += r.output_tokens
            total_cached += r.cached_tokens
            total_cache_write += r.cache_write_tokens
            c = call_cost(r, prices)
            if c is None:
                unpriced_calls += 1
            else:
                cost += c
            if r is review_raw:
                reviewer_cost += c or 0.0
                reviewer_in += r.input_tokens
                reviewer_out += r.output_tokens
                reviewer_cached += r.cached_tokens
                reviewer_write += r.cache_write_tokens

    calls = sum(models.values())
    claude_calls = sum(v for k, v in models.items() if k.lower().startswith("claude"))
    return {
        "threshold": threshold,
        "n": n,
        "p1_true": tp + fn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "p1_recall": tp / (tp + fn) if tp + fn else float("nan"),
        "p1_precision": tp / (tp + fp) if tp + fp else float("nan"),
        "p1_recall_pre_review": pre_tp / (pre_tp + pre_fn) if pre_tp + pre_fn else float("nan"),
        "board_recall": board_tp["a"] / (tp + fn) if tp + fn else float("nan"),
        "board_load": board["a"] / n if n else float("nan"),
        "rules": {
            rule: {
                "board_recall": board_tp[rule] / (tp + fn) if tp + fn else float("nan"),
                "board_load": board[rule] / n if n else float("nan"),
                "board": board[rule],
                "board_tp": board_tp[rule],
            }
            for rule in ROUTING_RULES
        },
        "escalation_share": escalated_n / n if n else float("nan"),
        "escalated": escalated_n,
        "safety_net_fired": net_fired,
        "safety_net_share": net_fired / n if n else float("nan"),
        "safety_net_on_true_p1": net_true_p1,
        "escalated_true_p1": escalated_true_p1,
        "calls": calls,
        "models": dict(models.most_common()),
        "claude_calls": claude_calls,
        "claude_call_share": claude_calls / calls if calls else float("nan"),
        "claude_message_share": claude_messages / n if n else float("nan"),
        "reviewer_calls": reviewer_calls,
        "reviewer_share": reviewer_calls / n if n else float("nan"),
        "reviewer_p1_fixed": reviewer_p1_fixed,
        "reviewer_changed": reviewer_changed,
        "reviewer_cost_usd": reviewer_cost,
        "reviewer_avg_input_tokens": reviewer_in / reviewer_calls if reviewer_calls else 0.0,
        "reviewer_avg_output_tokens": reviewer_out / reviewer_calls if reviewer_calls else 0.0,
        "reviewer_cached_tokens": reviewer_cached,
        "reviewer_cache_write_tokens": reviewer_write,
        "avg_input_tokens_per_call": (total_in + total_cached) / calls if calls else 0.0,
        "avg_output_tokens_per_call": total_out / calls if calls else 0.0,
        "avg_input_tokens_by_model": {
            k: sum(v) / len(v) for k, v in avg_in_by_model.items()
        },
        "cached_tokens": total_cached,
        "cache_write_tokens": total_cache_write,
        "cache_read_share": (
            total_cached / (total_in + total_cached) if total_in + total_cached else 0.0
        ),
        "est_cost_usd": cost,
        "est_cost_per_1k_usd": cost / n * 1000 if n else float("nan"),
        "unpriced_calls": unpriced_calls,
    }


def print_report(results: list[dict[str, Any]]) -> None:
    print("\n=== SignalFire dev evaluation ===")
    print("Cost figures are ESTIMATES from public list prices (bench/prices.json).")
    print("Routing rule a: final P1, excluded category, or low confidence.")
    print("Routing rule b: rule a, or the safety net fired.\n")
    header = (
        f"{'thr':>4} {'P1 recall':>15} {'P1 prec':>7} "
        f"{'P1onbrd a':>10} {'P1onbrd b':>10} {'brdload a':>9} {'brdload b':>9} "
        f"{'esc':>6} {'net':>6} {'rev':>5} {'rev$':>7} {'$/1k':>7} {'in/call':>8}"
    )
    print(header)
    for r in results:
        recall = f"{r['p1_recall']:.3f} ({r['tp']}/{r['p1_true']})"
        ra, rb = r["rules"]["a"], r["rules"]["b"]
        print(
            f"{r['threshold']:>4.1f} {recall:>15} {r['p1_precision']:>7.3f} "
            f"{ra['board_recall']:>10.3f} {rb['board_recall']:>10.3f} "
            f"{ra['board_load']:>9.3f} {rb['board_load']:>9.3f} "
            f"{r['escalation_share']:>6.3f} {r['safety_net_share']:>6.3f} "
            f"{r['reviewer_calls']:>5} {r['reviewer_cost_usd']:>7.3f} "
            f"{r['est_cost_per_1k_usd']:>7.3f} {r['avg_input_tokens_per_call']:>8.0f}"
        )
    print("\nDetail per threshold")
    for r in results:
        ra, rb = r["rules"]["a"], r["rules"]["b"]
        print(f"\nthreshold {r['threshold']:.1f}  (n={r['n']})")
        print(f"  P1 recall:        {r['p1_recall']:.3f}  ({r['tp']}/{r['p1_true']}, {r['fn']} missed; before reviewer {r['p1_recall_pre_review']:.3f})")
        print(f"  P1 precision:     {r['p1_precision']:.3f}  (tp={r['tp']}, fp={r['fp']})")
        print(f"  rule a (final P1 / low conf):  P1 on board {ra['board_recall']:.3f} ({ra['board_tp']}/{r['p1_true']}), board load {ra['board_load']:.3f} ({ra['board']}/{r['n']})")
        print(f"  rule b (+ safety net):         P1 on board {rb['board_recall']:.3f} ({rb['board_tp']}/{r['p1_true']}), board load {rb['board_load']:.3f} ({rb['board']}/{r['n']})")
        print(
            f"  escalation share: {r['escalation_share']:.3f}  ({r['escalated']}/{r['n']}; "
            f"{r['escalated_true_p1']}/{r['p1_true']} of true P1)"
        )
        print(
            f"  safety net fired: {r['safety_net_share']:.3f}  ({r['safety_net_fired']}/{r['n']}; "
            f"caught {r['safety_net_on_true_p1']}/{r['p1_true']} true P1)"
        )
        print(
            f"  Claude reviewer:  {r['reviewer_calls']} calls ({r['reviewer_share']:.1%} of messages), "
            f"fixed {r['reviewer_p1_fixed']} true P1, changed category on {r['reviewer_changed']}; "
            f"est. cost ${r['reviewer_cost_usd']:.4f}"
        )
        print(
            f"    reviewer tokens: avg {r['reviewer_avg_input_tokens']:.0f} input, "
            f"{r['reviewer_avg_output_tokens']:.0f} output; cached reads {r['reviewer_cached_tokens']}, "
            f"cache writes {r['reviewer_cache_write_tokens']}"
        )
        print(
            f"  model split ({r['calls']} calls): "
            + ", ".join(f"{k}={v}" for k, v in r["models"].items())
        )
        print(
            f"  Claude served:    {r['claude_calls']} calls ({r['claude_call_share']:.1%} of calls), "
            f"{r['claude_message_share']:.1%} of messages"
        )
        print(
            f"  avg per call:     {r['avg_input_tokens_per_call']:.0f} input tokens, "
            f"{r['avg_output_tokens_per_call']:.0f} output tokens"
        )
        print(
            f"  cached tokens:    {r['cached_tokens']} read ({r['cache_read_share']:.1%} of input), "
            f"{r['cache_write_tokens']} written"
        )
        unpriced = f" ({r['unpriced_calls']} unpriced calls excluded)" if r["unpriced_calls"] else ""
        print(
            f"  est. cost:        ${r['est_cost_usd']:.4f} total, "
            f"${r['est_cost_per_1k_usd']:.3f} per 1,000 messages{unpriced}"
        )


async def async_main(args: argparse.Namespace) -> None:
    messages = load_split(args.split)
    cache = load_cache(args.cache)
    have = sum(1 for m in messages if (m.tweet_id, "first") in cache and (m.tweet_id, "second") in cache)
    print(f"{args.split}: {len(messages)} messages, {have} fully cached, {len(messages) - have} to fetch")
    if not args.no_api and have < len(messages):
        made = await fill_cache(
            messages, cache, args.cache, args.concurrency, args.review_concurrency
        )
        print(f"API calls made this run: {made}; cache: {args.cache}")
    missing = [m.tweet_id for m in messages if (m.tweet_id, "first") not in cache or (m.tweet_id, "second") not in cache]
    if missing:
        raise SystemExit(f"{len(missing)} messages missing from cache (e.g. {missing[:3]}); rerun without --no-api")
    if os.environ.get("ANTHROPIC_API_KEY"):
        missing_review = [
            m.tweet_id
            for m in messages
            if review_could_be_used(
                parse_result(cache[(m.tweet_id, "first")].content),
                parse_result(cache[(m.tweet_id, "second")].content),
                safety_net_triggers(clean(m.text)),
            )
            and (m.tweet_id, "review") not in cache
        ]
        if missing_review:
            raise SystemExit(
                f"{len(missing_review)} messages missing the Claude reviewer answer from cache "
                f"(e.g. {missing_review[:3]}); rerun without --no-api"
            )

    prices = load_prices()
    thresholds = args.thresholds
    results = [score_threshold(messages, cache, t, prices) for t in thresholds]
    print_report(results)

    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"\nWrote {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="dev")
    parser.add_argument("--thresholds", default=",".join(str(t) for t in DEFAULT_THRESHOLDS))
    parser.add_argument("--cache", type=Path, default=CACHE_PATH)
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--review-concurrency", type=int, default=4)
    parser.add_argument("--no-api", action="store_true", help="score from cache only")
    parser.add_argument("--json", help="optional path to write the results as JSON")
    args = parser.parse_args()
    args.thresholds = [float(t) for t in args.thresholds.split(",") if t.strip()]
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
