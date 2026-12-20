"""Write serverless/prompt.json from the locked Python prompt and pipeline code.

The Vercel serverless function (serverless/try.js) must run the same locked
first pass, safety net and routing rule as signalfire/classify.py and
signalfire/pipeline.py. This script exports those constants so the function
never duplicates them by hand; tests/test_static.py asserts the file matches
the Python source.

    python scripts/sync_prompt.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from signalfire.classify import (  # noqa: E402
    FEW_SHOT,
    PROMPT_VERSION,
    SCHEMA_HINT,
    SYSTEM_PROMPT,
    FireworksClassifier,
)
from signalfire.data import LABEL_MAP  # noqa: E402
from signalfire.pipeline import SAFETY_NET_PATTERNS  # noqa: E402

OUT_PATH = ROOT / "serverless" / "prompt.json"
CONFIG_PATH = ROOT / "results" / "config.json"

MAX_CHARS = 400
PER_IP_PER_HOUR = 10
DAILY_CAP = 500


def js_pattern(pattern: re.Pattern[str]) -> dict[str, str]:
    """Translate a Python regex pattern + flags into JS RegExp source/flags."""
    source = pattern.pattern
    flags = ""
    if pattern.flags & re.IGNORECASE:
        flags += "i"
    if pattern.flags & re.MULTILINE:
        flags += "m"
    if pattern.flags & re.DOTALL:
        flags += "s"
    if source.startswith("(?i)"):
        source = source[4:]
        if "i" not in flags:
            flags += "i"
    return {"name": "", "source": source, "flags": flags}


def build_prompt() -> dict:
    config = (
        json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if CONFIG_PATH.exists()
        else {}
    )
    prefix = [{"role": "system", "content": SYSTEM_PROMPT}]
    for example_text, example_answer in FEW_SHOT:
        prefix.append({"role": "user", "content": FireworksClassifier._user_content(example_text)})
        prefix.append({"role": "assistant", "content": json.dumps(example_answer)})
    safety_net = []
    for name, pattern in SAFETY_NET_PATTERNS:
        entry = js_pattern(pattern)
        entry["name"] = name
        safety_net.append(entry)
    return {
        "prompt_version": PROMPT_VERSION,
        "system_prompt": SYSTEM_PROMPT,
        "prefix_messages": prefix,
        "schema_hint": SCHEMA_HINT,
        "user_content_prefix": "Post:\n",
        "user_content_suffix": f"\n\nReply with JSON matching this schema:\n{SCHEMA_HINT}",
        "threshold": float(config.get("threshold", 0.6)),
        "routing_rule": config.get("routing_rule", "a"),
        "claude_reviewer": False,
        "effort": "low",
        "auto_model": "auto",
        "labels": {k: {"lane": v[0], "priority": v[1]} for k, v in LABEL_MAP.items()},
        "safety_net": safety_net,
        "max_chars": MAX_CHARS,
        "limits": {"per_ip_per_hour": PER_IP_PER_HOUR, "daily_cap": DAILY_CAP},
    }


def main() -> None:
    prompt = build_prompt()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(prompt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PATH} (prompt {prompt['prompt_version']}, threshold {prompt['threshold']})")


if __name__ == "__main__":
    main()
