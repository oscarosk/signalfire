"""Triage a CSV of messages with the locked SignalFire pipeline.

    python -m signalfire.triage path/to/messages.csv
    python -m signalfire.triage messages.csv --out triaged.csv --text-col text

The input CSV needs a column of post text (auto-detected among text,
tweet_text, message, content, body; override with --text-col). Optional id and
timestamp columns are carried through to the output. Every row runs through the
locked configuration in results/config.json (prompt cat-v2, threshold 0.6,
routing rule (a), Claude reviewer on when ANTHROPIC_API_KEY is set).

The triaged CSV keeps your original columns (including the raw text) and adds:
clean_text, lane, priority, need, place, people, contact, reason, model (plus
route, model_error, latency_ms). One summary line is printed to stdout.
Handles and URLs are stripped into clean_text before any model call; the
original text column is left untouched. Post text is sent to the Fireworks API
(and the Anthropic API for reviewed posts) and is not stored anywhere except
the output CSV you choose.

Exit codes: 0 success, 2 missing/invalid key or input, 3 one or more rows had a
model error (the CSV is still written; a loud warning is printed).

Cost figures are estimates from public list prices (bench/prices.json).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from pathlib import Path
from typing import Any

from signalfire.classify import RawResponse
from signalfire.pipeline import Pipeline, PipelineOutcome

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "results" / "config.json"

TEXT_COLUMN_CANDIDATES = ("text", "tweet_text", "message", "content", "body")
OUTPUT_COLUMNS = (
    "clean_text",
    "lane",
    "priority",
    "need",
    "place",
    "people",
    "contact",
    "reason",
    "model",
    "route",
    "model_error",
    "latency_ms",
)


def load_locked_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "threshold": 0.6,
        "routing_rule": "a",
        "claude_reviewer": True,
        "prompt_version": "cat-v2",
    }


def detect_text_column(fieldnames: list[str], explicit: str | None = None) -> str:
    if explicit:
        if explicit not in fieldnames:
            raise ValueError(f"column {explicit!r} not found; columns are {fieldnames}")
        return explicit
    lowered = {name.lower(): name for name in fieldnames}
    for candidate in TEXT_COLUMN_CANDIDATES:
        if candidate in lowered:
            return lowered[candidate]
    if len(fieldnames) == 1:
        return fieldnames[0]
    raise ValueError(
        f"no text column found among {fieldnames}; pass --text-col (looked for {', '.join(TEXT_COLUMN_CANDIDATES)})"
    )


def read_messages(path: Path, text_col: str | None = None) -> tuple[list[dict[str, Any]], str]:
    """Read the CSV and return (rows, text column name). Each row keeps all its
    original columns; the text column is required."""
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"{path}: empty CSV (no header row)")
        column = detect_text_column(list(reader.fieldnames), text_col)
        rows = [row for row in reader if any((v or "").strip() for v in row.values())]
    return rows, column


def final_model(outcome: PipelineOutcome) -> str:
    if outcome.model_error is not None:
        return "none"
    if outcome.review_record is not None:
        return outcome.review_record.model
    if outcome.second_record is not None:
        return outcome.second_record.model
    return outcome.first_record.model


def outcome_cost(outcome: PipelineOutcome, prices: dict[str, dict[str, float]]) -> float:
    from bench.dev_eval import call_cost

    records = [
        r for r in (outcome.first_record, outcome.second_record, outcome.review_record)
        if r is not None and r.model != "none"
    ]
    return sum(call_cost(RawResponse(content="", **r.model_dump()), prices) or 0.0 for r in records)


def short_model_error(message: str | None) -> str:
    """A brief reason for the model_error column (no provider JSON, one line)."""
    if not message:
        return ""
    first = message.splitlines()[0]
    # Drop provider JSON / request ids: keep the stage and status only.
    cut = first.find("{")
    if cut != -1:
        first = first[:cut]
    first = first.strip().rstrip(":").strip()
    if len(first) > 120:
        first = first[:117].rstrip() + "..."
    return first


def build_output_row(original: dict[str, Any], outcome: PipelineOutcome, text_col: str) -> dict[str, Any]:
    row = dict(original)
    # Keep the original text column untouched; clean_text holds the cleaned
    # text (handles and URLs stripped) that was sent to the model.
    row["clean_text"] = outcome.text
    row.update({
        "lane": outcome.lane,
        "priority": outcome.final.priority or "",
        "need": outcome.final.need or "",
        "place": outcome.final.place or "",
        "people": outcome.final.people_count if outcome.final.people_count is not None else "",
        "contact": outcome.final.contact or "",
        "reason": outcome.final.reason or "",
        "model": final_model(outcome),
        "route": outcome.route,
        "model_error": short_model_error(outcome.model_error),
        "latency_ms": round(outcome.latency_ms, 1),
    })
    return row


async def triage_rows(
    rows: list[dict[str, Any]],
    text_col: str,
    pipeline: Pipeline,
    prices: dict[str, dict[str, float]] | None = None,
) -> tuple[list[dict[str, Any]], list[PipelineOutcome]]:
    async def one(row: dict[str, Any]) -> PipelineOutcome:
        raw = row.get(text_col) or ""
        row_id = row.get("id") or row.get("tweet_id") or row.get("message_id") or str(len(rows))
        return await pipeline.process(str(row_id), raw)

    outcomes = list(await asyncio.gather(*(one(row) for row in rows)))
    output = [build_output_row(row, outcome, text_col) for row, outcome in zip(rows, outcomes)]
    return output, outcomes


def summary_line(
    n: int,
    outcomes: list[PipelineOutcome],
    prices: dict[str, dict[str, float]] | None,
    out_path: Path,
    reviewer_off_reason: str | None = None,
) -> str:
    p1 = sum(1 for o in outcomes if o.final.priority == "P1" and o.model_error is None)
    board = sum(1 for o in outcomes if o.route == "board")
    errors = sum(1 for o in outcomes if o.model_error is not None)
    cost = sum(outcome_cost(o, prices) for o in outcomes) if prices else 0.0
    share = f"{board / n * 100:.1f}%" if n else "0.0%"
    line = (
        f"Triaged {n} messages: {p1} urgent (P1), {board} on board ({share}), "
        f"{errors} model errors; est. cost ${cost:.4f} (public list prices). Wrote {out_path}"
    )
    if reviewer_off_reason:
        line += f" [{reviewer_off_reason}]"
    return line


class MissingKeyError(RuntimeError):
    """Raised when FIREWORKS_API_KEY is not configured."""


async def run(
    in_path: Path,
    out_path: Path | None,
    text_col: str | None = None,
    *,
    pipeline: Pipeline | None = None,
    concurrency: int = 8,
) -> tuple[Path, str, int]:
    """Run the pipeline and write the triaged CSV.

    Returns (output path, summary line, number of model-error rows).
    """
    from bench.dev_eval import load_prices

    rows, column = read_messages(in_path, text_col)
    config = load_locked_config()
    prices = load_prices()

    owns_pipeline = pipeline is None
    reviewer_off_reason = None
    if owns_pipeline:
        if not os.environ.get("FIREWORKS_API_KEY"):
            raise MissingKeyError(
                "FIREWORKS_API_KEY is not set. Export it (or copy .env.example to .env and fill it in) "
                "and rerun; see README 'Use it in a real operation'."
            )
        use_reviewer = bool(config.get("claude_reviewer", True))
        if use_reviewer and not os.environ.get("ANTHROPIC_API_KEY"):
            use_reviewer = False
            reviewer_off_reason = "Claude reviewer off: ANTHROPIC_API_KEY not set"
        from signalfire.classify import FireworksClassifier

        classifier = FireworksClassifier(max_concurrency=concurrency)
        pipeline = Pipeline(
            classifier=classifier,
            threshold=float(config.get("threshold", 0.6)),
            rule=config.get("routing_rule", "a"),
            use_reviewer=use_reviewer,
        )

    assert pipeline is not None
    if owns_pipeline:
        async with pipeline:
            output, outcomes = await triage_rows(rows, column, pipeline, prices)
    else:
        output, outcomes = await triage_rows(rows, column, pipeline, prices)

    if out_path is None:
        out_path = in_path.with_name(in_path.stem + ".triaged.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    original_columns = list(rows[0].keys()) if rows else [column]
    extra_columns = [c for c in OUTPUT_COLUMNS if c not in original_columns]
    fieldnames = original_columns + extra_columns
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in output:
            writer.writerow(row)

    line = summary_line(len(output), outcomes, prices, out_path, reviewer_off_reason)
    model_errors = sum(1 for o in outcomes if o.model_error is not None)
    return out_path, line, model_errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv_path", type=Path, help="input CSV with a column of post text")
    parser.add_argument("--out", type=Path, default=None, help="output CSV (default: <input>.triaged.csv)")
    parser.add_argument("--text-col", default=None, help="name of the text column (auto-detected by default)")
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    if not args.csv_path.exists():
        print(f"error: {args.csv_path} not found", file=sys.stderr)
        return 2
    try:
        _, line, model_errors = asyncio.run(
            run(args.csv_path, args.out, args.text_col, concurrency=args.concurrency)
        )
    except MissingKeyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(line)
    if model_errors > 0:
        total = line.split(" messages:", 1)[0].replace("Triaged ", "")
        print(
            f"WARNING: {model_errors} of {total} rows had a model error; check the model_error column "
            "and rerun after fixing the API key or connection.",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
