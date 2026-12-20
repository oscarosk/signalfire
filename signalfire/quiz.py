"""Build the "You vs SignalFire" quiz data from the recorded arm A replay.

20 Kerala test posts sampled with a fixed seed: 5 truly urgent (P1) posts plus
15 non-urgent posts, ordered by tweet id. Each post carries the human label and
SignalFire's recorded decision (route, lane, predicted category, latency) so the
judge can compare their own urgent / not urgent calls with both.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from signalfire.data import LABEL_MAP
from signalfire.display import display_text

ROOT = Path(__file__).resolve().parent.parent
REPLAY_PATH = ROOT / "results" / "replay.jsonl"

SEED = 42
SIZE = 20
URGENT_COUNT = 5
TIME_LIMIT_SECONDS = 60


def build_quiz(replay_path: Path = REPLAY_PATH) -> dict[str, Any]:
    if not replay_path.exists():
        raise FileNotFoundError(
            f"{replay_path} not found; run scripts/make_replay.py (make replay) first"
        )
    rows = [
        json.loads(line)
        for line in replay_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    urgent = [r for r in rows if r.get("true_priority") == "P1"]
    other = [r for r in rows if r.get("true_priority") != "P1"]
    rng = random.Random(SEED)
    picked = rng.sample(urgent, min(URGENT_COUNT, len(urgent))) + rng.sample(
        other, SIZE - min(URGENT_COUNT, len(urgent))
    )
    picked.sort(key=lambda r: int(r["id"]))

    posts = []
    for r in picked:
        final = r["final"]
        lane, priority = LABEL_MAP[final["category"]]
        posts.append({
            "id": r["id"],
            "text": r.get("display_text") or display_text(r["text"]),
            "human_label": r.get("true_label"),
            "human_urgent": r.get("true_priority") == "P1",
            "signal": {
                "route": r["route"],
                "on_board": r["route"] == "board",
                "lane": r["lane"],
                "predicted_label": final["category"],
                "predicted_lane": lane,
                "predicted_priority": priority,
                "predicted_urgent": priority == "P1",
                "confidence": final["confidence"],
                "latency_ms": r["latency_ms"],
                "escalated": bool(r.get("escalated")),
                "claude_reviewed": r.get("claude_review") is not None,
                "model_error": r.get("model_error"),
            },
        })
    return {
        "seed": SEED,
        "size": len(posts),
        "urgent_true": sum(1 for p in posts if p["human_urgent"]),
        "time_limit_seconds": TIME_LIMIT_SECONDS,
        "source": "HumAID Kerala floods 2018 test split, arm A recorded replay",
        "posts": posts,
    }


if __name__ == "__main__":
    quiz = build_quiz()
    print(f"{quiz['size']} posts, {quiz['urgent_true']} truly urgent (seed {quiz['seed']})")
