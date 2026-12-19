"""Load the HumAID event splits from data/ and map labels to SignalFire lanes.

Run directly to print split sizes, label counts and sample rows per lane:

    python -m signalfire.data
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
EVENT = "kerala_floods_2018"
SPLITS = ("train", "dev", "test")

# HumAID label -> (lane, priority). Priority None means excluded from scoring.
LABEL_MAP: dict[str, tuple[str, str | None]] = {
    "requests_or_urgent_needs": ("urgent_request", "P1"),
    "missing_or_found_people": ("missing_found", "P1"),
    "injured_or_dead_people": ("injured", "P1"),
    "displaced_people_and_evacuations": ("other_p2", "P2"),
    "infrastructure_and_utility_damage": ("other_p2", "P2"),
    "rescue_volunteering_or_donation_effort": ("other_p2", "P2"),
    "caution_and_advice": ("background", "P3"),
    "other_relevant_information": ("background", "P3"),
    "sympathy_and_support": ("background", "P3"),
    "not_humanitarian": ("background", "P3"),
    "dont_know_cant_judge": ("excluded", None),
}

LANES = ("urgent_request", "missing_found", "injured", "other_p2", "background")

TWITTER_EPOCH_MS = 1288834974657


@dataclass(frozen=True)
class Message:
    tweet_id: str
    text: str
    label: str
    lane: str
    priority: str | None
    timestamp: datetime

    @property
    def excluded(self) -> bool:
        return self.priority is None


def tweet_timestamp(tweet_id: str | int) -> datetime:
    """Decode a Twitter snowflake ID to its creation time (UTC)."""
    ms = (int(tweet_id) >> 22) + TWITTER_EPOCH_MS
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def _read_records(path: Path) -> list[dict]:
    raw = path.read_text(encoding="utf-8")
    try:
        records = json.loads(raw)
    except json.JSONDecodeError:
        # JSON Lines fallback.
        records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if not isinstance(records, list):
        raise ValueError(f"{path}: expected a list of records")
    return records


def split_path(split: str, event: str = EVENT, data_dir: Path = DATA_DIR) -> Path:
    return data_dir / event / f"{split}.json"


def load_split(split: str, event: str = EVENT, data_dir: Path = DATA_DIR) -> list[Message]:
    """Load one split as a list of Messages, ordered by tweet timestamp."""
    path = split_path(split, event, data_dir)
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; run scripts/get_data.sh first")
    messages = []
    for row in _read_records(path):
        label = row["class_label"]
        if label not in LABEL_MAP:
            raise ValueError(f"{path}: unknown class_label {label!r}")
        lane, priority = LABEL_MAP[label]
        tweet_id = str(row["tweet_id"])
        messages.append(
            Message(
                tweet_id=tweet_id,
                text=row["tweet_text"],
                label=label,
                lane=lane,
                priority=priority,
                timestamp=tweet_timestamp(tweet_id),
            )
        )
    messages.sort(key=lambda m: (m.timestamp, int(m.tweet_id)))
    return messages


def load_all(event: str = EVENT, data_dir: Path = DATA_DIR) -> dict[str, list[Message]]:
    return {split: load_split(split, event, data_dir) for split in SPLITS}


def _one_line(text: str, width: int = 110) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= width else flat[: width - 1] + "…"


def main() -> None:
    splits = load_all()

    print("Split sizes")
    for split, messages in splits.items():
        print(f"  {split}: {len(messages)}")

    print("\nLabel counts per split")
    labels = list(LABEL_MAP)
    header = f"  {'label':<42}" + "".join(f"{s:>7}" for s in SPLITS)
    print(header)
    for label in labels:
        counts = [sum(1 for m in splits[s] if m.label == label) for s in SPLITS]
        print(f"  {label:<42}" + "".join(f"{c:>7}" for c in counts))

    print("\nFive sample rows per lane (from test, first five in chronological order)")
    for lane in LANES:
        rows = [m for m in splits["test"] if m.lane == lane][:5]
        print(f"\n[{lane}]")
        if not rows:
            print("  (none)")
            continue
        for m in rows:
            print(
                f"  {m.tweet_id} | {m.timestamp:%Y-%m-%d %H:%M} UTC | "
                f"{m.label} | {m.priority} | {_one_line(m.text)}"
            )


if __name__ == "__main__":
    main()
