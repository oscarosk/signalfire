"""Build results/replay.jsonl from the committed public replay and HumAID data.

results/replay_public.jsonl (committed) holds every field of the arm A replay
except the post text (``text`` and ``display_text``). This script joins it with
the HumAID Kerala 2018 test split (downloaded by scripts/get_data.py; public
Hugging Face download, no API key) and writes results/replay.jsonl, which is
git-ignored because it contains dataset text.

    python scripts/make_replay.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from signalfire.display import display_text  # noqa: E402
from signalfire.pipeline import clean  # noqa: E402

PUBLIC_PATH = ROOT / "results" / "replay_public.jsonl"
REPLAY_PATH = ROOT / "results" / "replay.jsonl"
DATA_PATH = ROOT / "data" / "kerala_floods_2018" / "test.json"

MISSING_DATA_HINT = (
    "HumAID data is missing: run `python scripts/get_data.py` first "
    "(downloads the Kerala test split; no API key needed), then rerun "
    "`python scripts/demo.py`."
)


class MissingDataError(FileNotFoundError):
    """Raised when the HumAID test split needed to rebuild the replay is absent."""


def load_public(path: Path = PUBLIC_PATH) -> list[dict]:
    if not path.exists():
        raise MissingDataError(f"{path} not found (it is committed in the repository)")
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def build_replay(data_path: Path = DATA_PATH, public_path: Path = PUBLIC_PATH) -> list[dict]:
    """Join replay_public.jsonl with the HumAID test split, in replay order."""
    public = load_public(public_path)
    if not data_path.exists():
        raise MissingDataError(MISSING_DATA_HINT)
    raw_rows = json.loads(data_path.read_text(encoding="utf-8"))
    by_id = {str(row["tweet_id"]): row for row in raw_rows}

    records: list[dict] = []
    for entry in public:
        row = by_id.get(str(entry["id"]))
        if row is None:
            raise MissingDataError(
                f"message {entry['id']} is not in {data_path}; rerun scripts/get_data.py"
            )
        if entry.get("true_label") is not None and row["class_label"] != entry["true_label"]:
            raise ValueError(
                f"label mismatch for {entry['id']}: replay_public says {entry['true_label']!r}, "
                f"HumAID says {row['class_label']!r}"
            )
        text = clean(row["tweet_text"])
        record = dict(entry)
        record["text"] = text
        record["display_text"] = display_text(text)
        records.append(record)
    return records


def write_replay(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )


def ensure_replay(
    replay_path: Path = REPLAY_PATH,
    data_path: Path = DATA_PATH,
    public_path: Path = PUBLIC_PATH,
) -> list[dict]:
    """Return the replay records, rebuilding replay.jsonl from the public file
    and the HumAID test split when it is missing."""
    if replay_path.exists():
        return [
            json.loads(line)
            for line in replay_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    records = build_replay(data_path=data_path, public_path=public_path)
    write_replay(replay_path, records)
    return records


def main() -> int:
    try:
        records = build_replay()
    except MissingDataError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    write_replay(REPLAY_PATH, records)
    board = sum(1 for r in records if r["route"] == "board")
    print(f"Wrote {REPLAY_PATH}: {len(records)} messages, {board} cards")
    return 0


if __name__ == "__main__":
    sys.exit(main())
