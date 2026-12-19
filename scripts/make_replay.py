"""Build results/replay.jsonl from the arm A test run for cached demo mode.

Reads the per-message arm A run (results/runs/A.jsonl), the raw response cache
(results/bench_cache.jsonl, for the first/second/review answers) and
results/config.json, and writes one replay line per test message ordered by
tweet timestamp. Text is the cleaned post (handles and URLs already stripped by
signalfire.pipeline.clean). The output contains dataset text: it is git-ignored.

    python scripts/make_replay.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.dev_eval import call_cost, load_prices  # noqa: E402
from signalfire.classify import PROMPT_VERSION, RawResponse, parse_result  # noqa: E402
from signalfire.data import LABEL_MAP, tweet_timestamp  # noqa: E402
from signalfire.display import display_text  # noqa: E402
from signalfire.pipeline import clean, escalation_reasons, safety_net_triggers  # noqa: E402

RUNS = ROOT / "results" / "runs"
CACHE_PATH = ROOT / "results" / "bench_cache.jsonl"
REPLAY_PATH = ROOT / "results" / "replay.jsonl"
CONFIG_PATH = ROOT / "results" / "config.json"


def text_key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def load_raw_cache(path: Path) -> dict[tuple[str, str], RawResponse]:
    cache: dict[tuple[str, str], RawResponse] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            if entry.get("prompt_version") != PROMPT_VERSION or "error" in entry:
                continue
            cache[(entry["stage"], entry["key"])] = RawResponse(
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


def main() -> None:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    threshold = float(config["threshold"])
    prices = load_prices()
    raw_cache = load_raw_cache(CACHE_PATH)
    run_path = RUNS / "A.jsonl"
    if not run_path.exists():
        raise SystemExit(f"{run_path} not found; run bench/run.py --split test --arms A first")

    lines = []
    for line in run_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        text = clean(rec["text"])
        key = text_key(text)
        first_raw = raw_cache.get(("first", key))
        if first_raw is None:
            raise SystemExit(f"no cached first-pass response for {rec['id']}")
        first = parse_result(first_raw.content)
        triggers = safety_net_triggers(text)
        reasons = escalation_reasons(first, triggers, threshold)
        escalated = bool(reasons)

        second = None
        second_raw = raw_cache.get(("second", key)) if escalated else None
        if second_raw is not None:
            second = parse_result(second_raw.content)

        claude_review = None
        review_raw = raw_cache.get(("review", key))
        if review_raw is not None and any(
            r["model"].lower().startswith("claude") for r in rec["records"]
        ):
            claude_review = parse_result(review_raw.content)

        records = [r for r in rec["records"] if r.get("model") != "none"]
        cost = sum(
            call_cost(RawResponse(content="", **r), prices) or 0.0 for r in records
        )
        final = rec["final"]
        priority = LABEL_MAP[final["category"]][1]
        lines.append({
            "id": rec["id"],
            "text": text,
            # Display only: mojibake fixed with ftfy, unshowable chars dropped.
            # The pipeline and the model always see "text".
            "display_text": display_text(text),
            "true_label": rec.get("true_label"),
            "true_priority": rec.get("true_priority"),
            "timestamp": tweet_timestamp(rec["id"]).isoformat(),
            "route": rec["route"],
            "lane": rec["lane"],
            "priority": priority,
            "first": first.model_dump(),
            "safety_net_triggers": triggers,
            "escalate_reasons": reasons,
            "escalated": escalated,
            "second": second.model_dump() if second is not None else None,
            "claude_review": claude_review.model_dump() if claude_review is not None else None,
            "final": final,
            "model_error": rec.get("model_error"),
            "records": records,
            "latency_ms": rec["latency_ms"],
            "cost_usd": cost,
            "group_id": None,
            "group_count": 1,
        })

    lines.sort(key=lambda r: (r["timestamp"], int(r["id"])))
    REPLAY_PATH.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in lines), encoding="utf-8"
    )
    board = sum(1 for r in lines if r["route"] == "board")
    print(f"Wrote {REPLAY_PATH}: {len(lines)} messages, {board} cards")


if __name__ == "__main__":
    main()
