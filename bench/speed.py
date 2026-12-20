"""Ultra-fast vs standard: same first-pass prompt and inputs on 100 Kerala test
posts (fixed seed).

    python bench/speed.py [--n 100] [--seed 42]

Calls the cat-v2 first-pass prompt (low effort, same system prompt and few-shot
examples, same cleaned post text) with ``deepseek-v4p1-flash-1214-ultrafast``
and with standard ``deepseek-v4p1-flash-1214``. Reports median and p95 latency,
answer agreement and estimated cost per 1,000 messages (public list prices,
bench/prices.json). Writes results/speed.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.dev_eval import call_cost, load_prices  # noqa: E402
from bench.run import percentile  # noqa: E402
from signalfire.classify import FireworksClassifier, RawResponse, parse_result  # noqa: E402
from signalfire.data import load_split  # noqa: E402
from signalfire.pipeline import clean  # noqa: E402

OUT_PATH = ROOT / "results" / "speed.json"
MODELS = {
    "ultrafast": "deepseek-v4p1-flash-1214-ultrafast",
    "standard": "deepseek-v4p1-flash-1214",
}


async def measure(
    model: str, texts: list[tuple[str, str]], concurrency: int
) -> list[dict[str, Any]]:
    async with FireworksClassifier(model=model, max_concurrency=concurrency) as classifier:
        # Warm-up call (not timed in the results) so connection setup and the
        # provider's prompt cache are in the same state for both models.
        try:
            await classifier.call_raw("Need drinking water in Aluva", effort="low", arm="speed")
        except Exception as exc:  # noqa: BLE001
            print(f"{model}: warm-up failed: {exc}")

        async def one(tweet_id: str, text: str) -> dict[str, Any]:
            try:
                raw = await classifier.call_raw(text, effort="low", arm="speed")
                result = parse_result(raw.content)
                return {
                    "id": tweet_id,
                    "model": model,
                    "served_model": raw.model,
                    "category": result.category,
                    "confidence": result.confidence,
                    "possibly_urgent": result.possibly_urgent,
                    "latency_ms": raw.latency_ms,
                    "input_tokens": raw.input_tokens,
                    "cached_tokens": raw.cached_tokens,
                    "output_tokens": raw.output_tokens,
                    "error": None,
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "id": tweet_id,
                    "model": model,
                    "served_model": None,
                    "category": None,
                    "confidence": None,
                    "possibly_urgent": None,
                    "latency_ms": None,
                    "input_tokens": 0,
                    "cached_tokens": 0,
                    "output_tokens": 0,
                    "error": str(exc)[:300],
                }

        return list(await asyncio.gather(*(one(i, t) for i, t in texts)))


def summarize(rows: list[dict[str, Any]], prices: dict[str, dict[str, float]]) -> dict[str, Any]:
    ok = [r for r in rows if r["error"] is None]
    latencies = [r["latency_ms"] for r in ok]
    cost = 0.0
    unpriced = 0
    for r in ok:
        c = call_cost(
            RawResponse(
                model=r["served_model"] or r["model"],
                content="",
                latency_ms=r["latency_ms"],
                input_tokens=r["input_tokens"],
                output_tokens=r["output_tokens"],
                effort="low",
                cached_tokens=r["cached_tokens"],
            ),
            prices,
        )
        if c is None:
            unpriced += 1
        else:
            cost += c
    n = len(rows)
    return {
        "model": rows[0]["model"] if rows else None,
        "n": n,
        "ok": len(ok),
        "errors": n - len(ok),
        "latency_ms_median": statistics.median(latencies) if latencies else None,
        "latency_ms_p95": percentile(latencies, 95) if latencies else None,
        "avg_input_tokens": sum(r["input_tokens"] for r in ok) / len(ok) if ok else 0.0,
        "avg_cached_tokens": sum(r["cached_tokens"] for r in ok) / len(ok) if ok else 0.0,
        "avg_output_tokens": sum(r["output_tokens"] for r in ok) / len(ok) if ok else 0.0,
        "est_cost_usd": cost,
        "est_cost_per_1k_usd": cost / n * 1000 if n else None,
        "unpriced_calls": unpriced,
        "served_models": dict(Counter(r["served_model"] for r in ok)),
    }


async def async_main(args: argparse.Namespace) -> None:
    messages = [m for m in load_split("test") if m.priority is not None]
    chosen = random.Random(args.seed).sample(messages, args.n)
    chosen.sort(key=lambda m: int(m.tweet_id))
    texts = [(m.tweet_id, clean(m.text)) for m in chosen]
    print(f"{len(texts)} Kerala test posts (seed {args.seed})")

    prices = load_prices()
    rows: dict[str, list[dict[str, Any]]] = {}
    for label in ("ultrafast", "standard"):
        model = MODELS[label]
        print(f"calling {model} ...")
        rows[label] = await measure(model, texts, args.concurrency)
        s = summarize(rows[label], prices)
        print(
            f"  {label}: median {s['latency_ms_median']:.0f} ms, p95 {s['latency_ms_p95']:.0f} ms, "
            f"errors {s['errors']}, est ${s['est_cost_per_1k_usd']:.3f}/1k"
        )

    by_id = {label: {r["id"]: r for r in rs} for label, rs in rows.items()}
    shared = [i for i in by_id["ultrafast"] if i in by_id["standard"]]
    both_ok = [
        i for i in shared
        if by_id["ultrafast"][i]["error"] is None and by_id["standard"][i]["error"] is None
    ]
    category_agree = sum(
        1 for i in both_ok
        if by_id["ultrafast"][i]["category"] == by_id["standard"][i]["category"]
    )
    p1 = {"requests_or_urgent_needs", "missing_or_found_people", "injured_or_dead_people"}
    p1_agree = sum(
        1 for i in both_ok
        if (by_id["ultrafast"][i]["category"] in p1) == (by_id["standard"][i]["category"] in p1)
    )
    urgent_flag_agree = sum(
        1 for i in both_ok
        if by_id["ultrafast"][i]["possibly_urgent"] == by_id["standard"][i]["possibly_urgent"]
    )

    out = {
        "split": "test",
        "event": "kerala_floods_2018",
        "n": len(texts),
        "seed": args.seed,
        "concurrency": args.concurrency,
        "prompt_version": "cat-v2",
        "effort": "low",
        "inputs": "identical cleaned first-pass inputs (system prompt + fixed few-shot prefix + post)",
        "models": MODELS,
        "results": {label: summarize(rs, prices) for label, rs in rows.items()},
        "agreement": {
            "both_ok": len(both_ok),
            "category_agree": category_agree,
            "category_agree_share": category_agree / len(both_ok) if both_ok else None,
            "p1_urgency_agree": p1_agree,
            "p1_urgency_agree_share": p1_agree / len(both_ok) if both_ok else None,
            "possibly_urgent_agree": urgent_flag_agree,
            "possibly_urgent_agree_share": urgent_flag_agree / len(both_ok) if both_ok else None,
        },
        "per_message": {
            label: [
                {k: r[k] for k in ("id", "served_model", "category", "confidence", "possibly_urgent",
                                   "latency_ms", "input_tokens", "cached_tokens", "output_tokens",
                                   "error")}
                for r in rs
            ]
            for label, rs in rows.items()
        },
        "notes": [
            "Cost figures are estimates from public list prices (bench/prices.json).",
            "Latency is per-call wall time measured by the client at the stated concurrency; "
            "a warm-up call per model ran before the timed calls and is not counted.",
            "Agreement is measured on the parsed category (and P1 urgency) of the two answers "
            "for the same posts.",
        ],
    }
    OUT_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT_PATH}")
    print(json.dumps({
        "results": out["results"],
        "agreement": out["agreement"],
    }, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
