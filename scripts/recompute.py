"""Recompute every Kerala headline number from the committed public replay and
the HumAID labels, and print a match/mismatch table against results/benchmark.json.

    python scripts/get_data.py      # once: public HumAID download, no API key
    python scripts/recompute.py

Reads results/replay_public.jsonl (every replay field except post text),
data/kerala_floods_2018/test.json (human labels), bench/prices.json and
results/benchmark.json. No API keys, no model calls. Exits 1 on any mismatch
or missing data.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.dev_eval import call_cost, load_prices  # noqa: E402
from bench.run import percentile  # noqa: E402
from signalfire.classify import RawResponse  # noqa: E402
from signalfire.data import LABEL_MAP  # noqa: E402
from signalfire.display import is_specific  # noqa: E402

PUBLIC_PATH = ROOT / "results" / "replay_public.jsonl"
DATA_PATH = ROOT / "data" / "kerala_floods_2018" / "test.json"
BENCHMARK_PATH = ROOT / "results" / "benchmark.json"
# One call in arm A was served by deepseek-v4p1-flash-1214, which had no entry
# in bench/prices.json when the Kerala benchmark ran (benchmark.json records
# unpriced_calls: 1). Its price was added later for the Ultra-fast vs standard
# speed comparison, so recompute treats it as unpriced to reproduce the
# committed benchmark.json exactly.
UNPRICED_AT_BENCHMARK = {"deepseek-v4p1-flash-1214"}

MISSING_DATA_HINT = (
    "HumAID labels are missing: run `python scripts/get_data.py` first "
    "(public Hugging Face download, no API key), then rerun `python scripts/recompute.py`."
)


class MissingLabelsError(FileNotFoundError):
    pass


def _load_public(path: Path = PUBLIC_PATH) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def recompute(
    public_path: Path = PUBLIC_PATH,
    data_path: Path = DATA_PATH,
    prices: dict[str, dict[str, float]] | None = None,
) -> dict[str, Any]:
    if not data_path.exists():
        raise MissingLabelsError(MISSING_DATA_HINT)
    prices = prices or load_prices()
    rows = _load_public(public_path)
    humaid = {str(r["tweet_id"]): r["class_label"] for r in json.loads(data_path.read_text(encoding="utf-8"))}
    scored_ids = {tid for tid, label in humaid.items() if LABEL_MAP[label][1] is not None}

    # Join check: the public replay must cover exactly the scored test split
    # and its stored labels must match the HumAID labels.
    replay_ids = {str(r["id"]) for r in rows}
    label_mismatches = [
        r["id"] for r in rows
        if humaid.get(str(r["id"])) != r.get("true_label")
        or LABEL_MAP[humaid[str(r["id"])]][1] != r.get("true_priority")
    ]
    if replay_ids != scored_ids or label_mismatches:
        raise ValueError(
            f"replay_public.jsonl does not match the HumAID test split: "
            f"missing={len(scored_ids - replay_ids)}, extra={len(replay_ids - scored_ids)}, "
            f"label mismatches={len(label_mismatches)}"
        )

    n = len(rows)
    p1_true = sum(1 for r in rows if r["true_priority"] == "P1")
    tp = fp = fn = board = board_tp = model_errors = claude_messages = 0
    models: Counter[str] = Counter()
    claude_calls = 0
    claude_cost = 0.0
    cost = 0.0
    unpriced = 0
    cached_tokens = input_tokens = output_tokens = 0
    latencies: list[float] = []

    for r in rows:
        true_p1 = r["true_priority"] == "P1"
        errored = r.get("model_error") is not None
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
        recs = [rec for rec in r["records"] if rec.get("model") != "none"]
        if any(rec["model"].lower().startswith("claude") for rec in recs):
            claude_messages += 1
        for rec in recs:
            models[rec["model"]] += 1
            input_tokens += rec["input_tokens"]
            cached_tokens += rec["cached_tokens"]
            output_tokens += rec["output_tokens"]
            c = (
                None
                if rec["model"] in UNPRICED_AT_BENCHMARK
                else call_cost(RawResponse(content="", **rec), prices)
            )
            if c is None:
                unpriced += 1
            else:
                cost += c
            if rec["model"].lower().startswith("claude"):
                claude_calls += 1
                claude_cost += c or 0.0
        latencies.append(r["latency_ms"] or 0.0)

    calls = sum(models.values())
    metrics: dict[str, Any] = {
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

    changed = fixed = lost = 0
    for r in rows:
        review = r.get("claude_review")
        if review is None:
            continue
        pre = r["second"] if (r.get("escalated") and r.get("second") is not None) else r["first"]
        if review["category"] == pre["category"]:
            continue
        changed += 1
        true_p1 = r["true_priority"] == "P1"
        pre_p1 = LABEL_MAP[pre["category"]][1] == "P1"
        rev_p1 = LABEL_MAP[review["category"]][1] == "P1"
        if true_p1 and rev_p1 and not pre_p1:
            fixed += 1
        if true_p1 and pre_p1 and not rev_p1:
            lost += 1
    metrics["reviewer"] = {
        "calls": claude_calls,
        "cost_usd": claude_cost,
        "changed_category": changed,
        "p1_fixed": fixed,
        "p1_lost": lost,
    }

    board_rows = [r for r in rows if r["route"] == "board"]
    specific = [r for r in board_rows if is_specific(r["final"])]
    specific_urgent = sum(1 for r in specific if r["true_priority"] == "P1")
    board_urgent = sum(1 for r in board_rows if r["true_priority"] == "P1")
    specific_stats = {
        "count": specific_urgent,
        "total": board_tp,
        "cards_specific": len(specific),
        "cards_total": len(board_rows),
    }
    missed = sum(1 for r in rows if r["true_priority"] == "P1" and r["route"] != "board")
    return {
        "metrics": metrics,
        "specific": specific_stats,
        "missed": missed,
        "joined": len(rows),
    }


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a == b
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) and math.isnan(b):
            return True
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    return a == b


def main() -> int:
    try:
        result = recompute()
    except MissingLabelsError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"MISMATCH: {exc}", file=sys.stderr)
        return 1

    benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    arm = benchmark["arms"]["A"]
    comparisons = benchmark["comparisons"]
    rows_out: list[tuple[str, str, str, bool]] = []

    def fmt(v: Any) -> str:
        if isinstance(v, float):
            return f"{v:.6f}"
        return str(v)

    for key, expected in arm.items():
        if key == "reviewer":
            for sub, sub_expected in expected.items():
                actual = result["metrics"]["reviewer"].get(sub)
                rows_out.append((f"reviewer.{sub}", fmt(actual), fmt(sub_expected), _same(actual, sub_expected)))
            continue
        actual = result["metrics"].get(key)
        rows_out.append((key, fmt(actual), fmt(expected), _same(actual, expected)))

    spec_expected = comparisons["arm_a_board_p1_specific"]
    for key in ("count", "total", "cards_specific", "cards_total"):
        actual = result["specific"][key]
        rows_out.append((f"specific.{key}", fmt(actual), fmt(spec_expected[key]), _same(actual, spec_expected[key])))
    missed_expected = comparisons["arm_a_missed_board_p1"]["count"]
    rows_out.append(("missed_board_p1", fmt(result["missed"]), fmt(missed_expected), _same(result["missed"], missed_expected)))
    rows_out.append((
        "HumAID labels joined",
        f"{result['joined']} posts",
        f"{arm['n']} posts",
        result["joined"] == arm["n"],
    ))

    width = max(len(r[0]) for r in rows_out)
    print(f"{'Metric':<{width}}  {'Recomputed':<28}  {'benchmark.json':<28}  Result")
    print(f"{'-' * width}  {'-' * 28}  {'-' * 28}  ------")
    for name, actual, expected, ok in rows_out:
        print(f"{name:<{width}}  {actual[:28]:<28}  {expected[:28]:<28}  {'MATCH' if ok else 'MISMATCH'}")
    failed = [r for r in rows_out if not r[3]]
    print(f"\n{len(rows_out) - len(failed)}/{len(rows_out)} checks match benchmark.json")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
