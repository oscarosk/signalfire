"""The committed public replay plus the HumAID test split must rebuild
results/replay.jsonl exactly (no keys needed)."""

import json
from pathlib import Path

import pytest

from scripts.make_replay import (
    DATA_PATH,
    PUBLIC_PATH,
    REPLAY_PATH,
    MissingDataError,
    build_replay,
    ensure_replay,
)

ROOT = Path(__file__).resolve().parent.parent
BENCHMARK_PATH = ROOT / "results" / "benchmark.json"


def _load(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_replay_public_is_committed_without_post_text():
    assert PUBLIC_PATH.exists()
    rows = _load(PUBLIC_PATH)
    assert len(rows) == 1582
    for row in rows:
        assert "text" not in row and "display_text" not in row
        assert row["final"]["category"]
        assert row["true_label"] and row["true_priority"]
        assert row["records"]
    board = sum(1 for r in rows if r["route"] == "board")
    assert board == 353
    if BENCHMARK_PATH.exists():
        bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))["arms"]["A"]
        assert len(rows) == bench["n"] and board == bench["board"]


def test_public_replay_plus_hum_aid_rebuilds_replay_exactly():
    if not DATA_PATH.exists() or not REPLAY_PATH.exists():
        pytest.skip("needs data/kerala_floods_2018/test.json and results/replay.jsonl")
    rebuilt = build_replay()
    assert rebuilt == _load(REPLAY_PATH)


def test_missing_data_raises_clear_instruction(tmp_path):
    with pytest.raises(MissingDataError) as exc:
        build_replay(data_path=tmp_path / "missing.json")
    assert "scripts/get_data.py" in str(exc.value)
    with pytest.raises(MissingDataError):
        ensure_replay(
            replay_path=tmp_path / "replay.jsonl",
            data_path=tmp_path / "missing.json",
        )
