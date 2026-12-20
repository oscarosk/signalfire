"""Count the serving models Nexus Auto chose on arm A (first pass vs escalation)
and the Claude reviewer calls, from the cached arm A run records.

    python scripts/routing.py

Reads results/runs/A.jsonl (git-ignored: it contains dataset text) and writes
results/routing.json (aggregate counts only, committed). Shown in the board's
report card.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN_PATH = ROOT / "results" / "runs" / "A.jsonl"
OUT_PATH = ROOT / "results" / "routing.json"


def main() -> None:
    if not RUN_PATH.exists():
        raise SystemExit(f"{RUN_PATH} not found; run bench/run.py --split test --arms A first")
    rows = [
        json.loads(line)
        for line in RUN_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    first: Counter[str] = Counter()
    escalation: Counter[str] = Counter()
    claude: Counter[str] = Counter()
    first_messages = escalation_messages = claude_messages = 0
    for row in rows:
        saw_first = saw_esc = saw_claude = False
        for rec in row["records"]:
            model = rec["model"]
            effort = rec["effort"]
            if model.lower().startswith("claude"):
                claude[model] += 1
                saw_claude = True
            elif effort == "high":
                escalation[model] += 1
                saw_esc = True
            else:
                first[model] += 1
                saw_first = True
        first_messages += int(saw_first)
        escalation_messages += int(saw_esc)
        claude_messages += int(saw_claude)

    total_calls = sum(first.values()) + sum(escalation.values()) + sum(claude.values())
    out = {
        "source": "results/runs/A.jsonl (arm A, locked config, Kerala test split)",
        "messages": len(rows),
        "total_calls": total_calls,
        "first_pass": {
            "calls": sum(first.values()),
            "messages": first_messages,
            "by_model": dict(first.most_common()),
        },
        "escalation": {
            "calls": sum(escalation.values()),
            "messages": escalation_messages,
            "by_model": dict(escalation.most_common()),
        },
        "claude_reviewer": {
            "calls": sum(claude.values()),
            "messages": claude_messages,
            "share_of_calls": sum(claude.values()) / total_calls if total_calls else 0.0,
            "by_model": dict(claude.most_common()),
        },
        "notes": [
            "First pass and escalation both call Nexus Auto (model 'auto'); the serving model is "
            "the 'model' field Fireworks returns on each response.",
            "Claude reviewer calls go directly to the Anthropic API (claude-sonnet-5-5).",
        ],
    }
    OUT_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Wrote {OUT_PATH}")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    sys.exit(main())
