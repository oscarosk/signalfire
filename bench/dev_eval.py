"""Evaluate the SignalFire pipeline on the dev split and tune the threshold.

Every raw model response (first pass and escalation pass, for every message) is
cached in results/dev_cache.jsonl, so thresholds can be re-scored with no new
API calls:

    python bench/dev_eval.py                 # fills the cache, then scores
    python bench/dev_eval.py --no-api        # scores from the cache only

Cost figures are estimates from public list prices (bench/prices.json).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from signalfire.classify import (  # noqa: E402
    PROMPT_VERSION,
    FireworksClassifier,
    RawResponse,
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


async def fill_cache(
    messages: list[Message],
    cache: dict[tuple[str, str], RawResponse],
    path: Path,
    concurrency: int,
) -> int:
    """Fetch any missing first/second pass responses. Returns number of API calls made."""
    write_lock = asyncio.Lock()
    made = 0

    async with FireworksClassifier(max_concurrency=concurrency) as classifier:

        async def ensure(message: Message) -> None:
            nonlocal made
            tid = message.tweet_id
            text = clean(message.text)
            first = cache.get((tid, "first"))
            if first is None:
                raw = await classifier.call_raw(text, effort="low", arm="A")
                async with write_lock:
                    cache[(tid, "first")] = raw
                    append_cache(path, tid, "first", raw)
                    made += 1
                first = raw
            if (tid, "second") not in cache:
                previous = parse_result(first.content)
                raw = await classifier.call_raw(
                    text, effort="high", previous=previous, arm="A"
                )
                async with write_lock:
                    cache[(tid, "second")] = raw
                    append_cache(path, tid, "second", raw)
                    made += 1

        await asyncio.gather(*(ensure(m) for m in messages))
    return made


# --------------------------------------------------------------------------- cost


def load_prices(path: Path = PRICES_PATH) -> dict[str, dict[str, float]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["models"]


def call_cost(raw: RawResponse, prices: dict[str, dict[str, float]]) -> float | None:
    price = prices.get(raw.model)
    if price is None:
        return None
    return (raw.input_tokens * price["input"] + raw.output_tokens * price["output"]) / 1_000_000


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
    board = 0
    board_tp = 0
    escalated_n = 0
    net_fired = 0
    net_true_p1 = 0
    escalated_true_p1 = 0
    models: Counter[str] = Counter()
    claude_messages = 0
    cost = 0.0
    unpriced_calls = 0
    for m in scored:
        first_raw = cache[(m.tweet_id, "first")]
        second_raw = cache[(m.tweet_id, "second")]
        first = parse_result(first_raw.content)
        second = parse_result(second_raw.content)
        triggers = safety_net_triggers(clean(m.text))
        reasons = escalation_reasons(first, triggers, threshold)
        escalated = bool(reasons)
        final = second if escalated else first
        destination = route(final, threshold)

        true_p1 = m.priority == "P1"
        pred_p1 = final.priority == "P1"
        if true_p1 and pred_p1:
            tp += 1
        elif pred_p1:
            fp += 1
        elif true_p1:
            fn += 1
        if destination == "board":
            board += 1
            if true_p1:
                board_tp += 1
        if escalated:
            escalated_n += 1
        if triggers:
            net_fired += 1
        if true_p1 and triggers:
            net_true_p1 += 1
        if true_p1 and escalated:
            escalated_true_p1 += 1

        used = [first_raw] + ([second_raw] if escalated else [])
        if any(r.model.lower().startswith("claude") for r in used):
            claude_messages += 1
        for r in used:
            models[r.model] += 1
            c = call_cost(r, prices)
            if c is None:
                unpriced_calls += 1
            else:
                cost += c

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
        "board_recall": board_tp / (tp + fn) if tp + fn else float("nan"),
        "board_load": board / n if n else float("nan"),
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
        "est_cost_usd": cost,
        "est_cost_per_1k_usd": cost / n * 1000 if n else float("nan"),
        "unpriced_calls": unpriced_calls,
    }


def print_report(results: list[dict[str, Any]]) -> None:
    print("\n=== SignalFire dev evaluation ===")
    print("Cost figures are ESTIMATES from public list prices (bench/prices.json).\n")
    header = f"{'threshold':>9} {'P1 recall':>16} {'P1 prec':>8} {'board load':>10} {'esc share':>10} {'safety net':>11} {'est $/1k':>9}"
    print(header)
    for r in results:
        recall = f"{r['p1_recall']:.3f} ({r['tp']}/{r['p1_true']})"
        print(
            f"{r['threshold']:>9.1f} {recall:>16} {r['p1_precision']:>8.3f} "
            f"{r['board_load']:>10.3f} {r['escalation_share']:>10.3f} "
            f"{r['safety_net_share']:>11.3f} {r['est_cost_per_1k_usd']:>9.3f}"
        )
    print("\nDetail per threshold")
    for r in results:
        print(f"\nthreshold {r['threshold']:.1f}  (n={r['n']})")
        print(f"  P1 recall:        {r['p1_recall']:.3f}  ({r['tp']}/{r['p1_true']}, {r['fn']} missed)")
        print(f"  P1 precision:     {r['p1_precision']:.3f}  (tp={r['tp']}, fp={r['fp']})")
        print(f"  P1 on board:      {r['board_recall']:.3f}  (true P1 routed to board / all true P1)")
        print(f"  board load:       {r['board_load']:.3f}  (share of messages shown to a human)")
        print(
            f"  escalation share: {r['escalation_share']:.3f}  ({r['escalated']}/{r['n']}; "
            f"{r['escalated_true_p1']}/{r['p1_true']} of true P1)"
        )
        print(
            f"  safety net fired: {r['safety_net_share']:.3f}  ({r['safety_net_fired']}/{r['n']}; "
            f"caught {r['safety_net_on_true_p1']}/{r['p1_true']} true P1)"
        )
        print(
            f"  model split ({r['calls']} calls): "
            + ", ".join(f"{k}={v}" for k, v in r["models"].items())
        )
        print(
            f"  Claude served:    {r['claude_calls']} calls ({r['claude_call_share']:.1%} of calls), "
            f"{r['claude_message_share']:.1%} of messages"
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
        made = await fill_cache(messages, cache, args.cache, args.concurrency)
        print(f"API calls made this run: {made}; cache: {args.cache}")
    missing = [m.tweet_id for m in messages if (m.tweet_id, "first") not in cache or (m.tweet_id, "second") not in cache]
    if missing:
        raise SystemExit(f"{len(missing)} messages missing from cache (e.g. {missing[:3]}); rerun without --no-api")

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
    parser.add_argument("--no-api", action="store_true", help="score from cache only")
    parser.add_argument("--json", help="optional path to write the results as JSON")
    args = parser.parse_args()
    args.thresholds = [float(t) for t in args.thresholds.split(",") if t.strip()]
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
