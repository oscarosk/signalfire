"""Tests for the operational CSV triage CLI (python -m signalfire.triage)."""

import asyncio
import csv
from pathlib import Path

import pytest

from signalfire.classify import CallRecord, Classification, TriageResult
from signalfire.pipeline import Pipeline
from signalfire.triage import (
    OUTPUT_COLUMNS,
    detect_text_column,
    read_messages,
    run,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample_messages_invented.csv"


class StubClassifier:
    """Urgent when the post mentions water or injured; otherwise not urgent."""

    def __init__(self):
        self.calls = 0

    async def classify(self, text, *, effort="low", previous=None, arm="A"):
        self.calls += 1
        if "water" in text.lower():
            result = TriageResult(
                category="requests_or_urgent_needs",
                confidence=0.93,
                possibly_urgent=True,
                need="drinking water",
                place="Rasuwa",
                people_count=12,
                contact="9847556550",
                reason="Asks for water for stranded people.",
            )
        else:
            result = TriageResult(
                category="sympathy_and_support",
                confidence=0.9,
                possibly_urgent=False,
                reason="A prayer.",
            )
        record = CallRecord(
            model="stub-model", latency_ms=5.0, input_tokens=10, output_tokens=5, effort=effort
        )
        return Classification(result=result, record=record)

    async def aclose(self):
        pass


def make_pipeline():
    return Pipeline(
        classifier=StubClassifier(),
        reviewer=None,
        threshold=0.6,
        rule="a",
        use_reviewer=False,
    )


def test_detect_text_column():
    assert detect_text_column(["id", "timestamp", "text"]) == "text"
    assert detect_text_column(["id", "tweet_text"]) == "tweet_text"
    assert detect_text_column(["only"]) == "only"
    assert detect_text_column(["id", "body"], explicit="body") == "body"
    with pytest.raises(ValueError):
        detect_text_column(["id", "foo"])
    with pytest.raises(ValueError):
        detect_text_column(["id", "text"], explicit="nope")


def test_triage_cli_writes_triaged_csv_and_summary(tmp_path):
    src = tmp_path / "messages.csv"
    with src.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["id", "timestamp", "text"])
        writer.writeheader()
        writer.writerow({"id": "m1", "timestamp": "2026-08-26T09:00:00Z",
                         "text": "Need drinking water @helper https://t.co/x for 12 people, call 9847556550"})
        writer.writerow({"id": "m2", "timestamp": "2026-08-26T09:05:00Z",
                         "text": "Praying for everyone affected"})

    out = tmp_path / "out.csv"
    out_path, line = asyncio.run(run(src, out, pipeline=make_pipeline()))
    assert out_path == out
    assert "Triaged 2 messages" in line
    assert "1 urgent (P1)" in line
    assert "1 on board (50.0%)" in line
    assert "0 model errors" in line

    with out.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    for column in OUTPUT_COLUMNS:
        assert column in rows[0]
    first, second = rows
    assert first["id"] == "m1" and first["timestamp"] == "2026-08-26T09:00:00Z"
    assert first["lane"] == "urgent_request"
    assert first["priority"] == "P1"
    assert first["need"] == "drinking water"
    assert first["place"] == "Rasuwa"
    assert first["people"] == "12"
    assert first["contact"] == "9847556550"
    assert first["reason"] == "Asks for water for stranded people."
    assert first["model"] == "stub-model"
    assert first["route"] == "board"
    # handles and URLs are stripped from the text before any model call
    assert "@helper" not in first["text"] and "https://" not in first["text"]
    assert second["lane"] == "background"
    assert second["priority"] == "P3"
    assert second["route"] == "store"


def test_default_output_path(tmp_path):
    src = tmp_path / "helpline.csv"
    src.write_text("text\nNeed water urgently in Rasuwa\n", encoding="utf-8")
    out_path, _ = asyncio.run(run(src, None, pipeline=make_pipeline()))
    assert out_path == tmp_path / "helpline.triaged.csv"
    assert out_path.exists()


def test_sample_csv_is_invented_and_readable():
    rows, column = read_messages(SAMPLE)
    assert column == "text"
    assert len(rows) == 10
    for row in rows:
        assert "invented" in row["source"].lower()
        assert "not from humaid" in row["source"].lower()
        assert row["text"].strip()
        assert len(row["text"]) <= 400
