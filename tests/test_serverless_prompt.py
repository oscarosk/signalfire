"""The serverless "Try a post" prompt must equal the locked Python prompt and
pipeline constants (no drift between serverless/prompt.json and the source)."""

import json

from signalfire.classify import FEW_SHOT, PROMPT_VERSION, SYSTEM_PROMPT
from signalfire.data import LABEL_MAP
from signalfire.pipeline import SAFETY_NET_PATTERNS
from scripts.sync_prompt import OUT_PATH, build_prompt


def test_serverless_prompt_file_matches_python_source():
    on_disk = json.loads(OUT_PATH.read_text(encoding="utf-8"))
    expected = build_prompt()
    assert on_disk == expected
    assert on_disk["prompt_version"] == PROMPT_VERSION == "cat-v2"
    assert on_disk["system_prompt"] == SYSTEM_PROMPT
    assert on_disk["threshold"] == 0.6
    assert on_disk["claude_reviewer"] is False
    assert on_disk["max_chars"] == 400
    assert on_disk["limits"] == {"per_ip_per_hour": 10, "daily_cap": 500}
    # system + two turns per few-shot example
    assert len(on_disk["prefix_messages"]) == 1 + 2 * len(FEW_SHOT)
    assert on_disk["labels"] == {
        k: {"lane": v[0], "priority": v[1]} for k, v in LABEL_MAP.items()
    }
    assert [p["name"] for p in on_disk["safety_net"]] == [n for n, _ in SAFETY_NET_PATTERNS]
    # JS RegExp source/flags must not contain Python-only inline flags
    for pattern in on_disk["safety_net"]:
        assert "(?i)" not in pattern["source"]
        assert set(pattern["flags"]) <= {"i", "m", "s"}
