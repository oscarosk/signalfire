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
    main,
    read_messages,
    run,
    short_model_error,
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
    out_path, line, model_errors = asyncio.run(run(src, out, pipeline=make_pipeline()))
    assert out_path == out
    assert model_errors == 0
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
    # the original text column is kept; clean_text has handles and URLs stripped
    assert "@helper" in first["text"] and "https://t.co/x" in first["text"]
    assert "@helper" not in first["clean_text"] and "https://" not in first["clean_text"]
    assert "Need drinking water" in first["clean_text"]
    assert first["model_error"] == ""
    assert second["lane"] == "background"
    assert second["priority"] == "P3"
    assert second["route"] == "store"


def test_default_output_path(tmp_path):
    src = tmp_path / "helpline.csv"
    src.write_text("text\nNeed water urgently in Rasuwa\n", encoding="utf-8")
    out_path, _, errors = asyncio.run(run(src, None, pipeline=make_pipeline()))
    assert out_path == tmp_path / "helpline.triaged.csv"
    assert errors == 0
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


def test_short_model_error_is_brief_and_one_line():
    raw = (
        'first pass failed: HTTP 401: {"error":{"message":"The API key you provided is invalid.",'
        '"type":"error"},"request_id":"chatcmpl-abc"}'
    )
    assert short_model_error(raw) == "first pass failed: HTTP 401"
    assert short_model_error("first pass failed: HTTP 500 after retries\nsecond line") == (
        "first pass failed: HTTP 500 after retries"
    )
    assert short_model_error(None) == ""
    long = "claude reviewer failed: " + "x" * 200
    assert len(short_model_error(long)) <= 120


class FailingClassifier(StubClassifier):
    async def classify(self, text, *, effort="low", previous=None, arm="A"):
        from signalfire.classify import ClassificationError

        raise ClassificationError(
            'HTTP 401: {"error":{"message":"The API key you provided is invalid."},"request_id":"chatcmpl-x"}'
        )


def test_model_errors_produce_short_reason_and_exit_code_3(tmp_path, capsys, monkeypatch):
    src = tmp_path / "messages.csv"
    src.write_text("text\nNeed drinking water urgently\n", encoding="utf-8")
    pipeline = Pipeline(
        classifier=FailingClassifier(), reviewer=None, threshold=0.6, rule="a", use_reviewer=False
    )
    out = tmp_path / "out.csv"
    _, line, model_errors = asyncio.run(run(src, out, pipeline=pipeline))
    assert model_errors == 1
    assert "1 model errors" in line
    with out.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["lane"] == "needs_human_check"
    assert rows[0]["model"] == "none"
    assert rows[0]["model_error"] == "first pass failed: HTTP 401"
    assert "request_id" not in rows[0]["model_error"]

    # main() prints a loud warning and exits 3 when rows have model errors
    async def fake_run(*args, **kwargs):
        return out, "Triaged 1 messages: 0 urgent (P1), 1 on board (100.0%), 1 model errors; est. cost $0.0000. Wrote out.csv", 1

    monkeypatch.setattr("signalfire.triage.run", fake_run)
    monkeypatch.setattr("sys.argv", ["signalfire.triage", str(src)])
    assert main() == 3
    captured = capsys.readouterr()
    assert "WARNING: 1 of 1 rows had a model error" in captured.err
    assert "Triaged 1 messages" in captured.out


def test_missing_key_exits_2_with_friendly_message(tmp_path):
    import os
    import subprocess
    import sys

    src = tmp_path / "messages.csv"
    src.write_text("text\nNeed drinking water urgently\n", encoding="utf-8")
    env = os.environ.copy()
    env["FIREWORKS_API_KEY"] = ""  # prevents python-dotenv from loading a repo .env
    proc = subprocess.run(
        [sys.executable, "-m", "signalfire.triage", str(src), "--out", str(tmp_path / "o.csv")],
        cwd=ROOT, env=env, text=True, capture_output=True,
    )
    assert proc.returncode == 2
    assert "FIREWORKS_API_KEY is not set" in proc.stderr
    assert "Traceback" not in proc.stderr
