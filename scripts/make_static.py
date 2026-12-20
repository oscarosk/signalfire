"""Build the static live demo into web/static-dist (git-ignored).

- Builds the board with the static flag (vite --mode static): no server, no
  API keys; the board plays a pre-recorded event file in the browser and reads
  summary data from JSON files.
- Records the event file by saving exactly what the cached /stream sends
  (signalfire.server.cached_stream), so the on-screen numbers match
  results/benchmark.json.
- Copies the summary data as JSON files: benchmark.json, config.json,
  routing.json, specific_stats.json and summary.md.

    python scripts/make_static.py [--skip-build]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.demo import find_node  # noqa: E402

WEB = ROOT / "web"
STATIC_DIST = WEB / "static-dist"
DATA_DIR = STATIC_DIST / "data"
RESULTS = ROOT / "results"


def parse_sse_frame(frame: str) -> dict[str, Any]:
    event = None
    data_lines: list[str] = []
    for line in frame.splitlines():
        if line.startswith("event: "):
            event = line[len("event: "):]
        elif line.startswith("data: "):
            data_lines.append(line[len("data: "):])
    if event is None or not data_lines:
        raise ValueError(f"unexpected SSE frame: {frame[:120]!r}")
    return {"event": event, "data": json.loads("\n".join(data_lines))}


async def record_stream() -> list[dict[str, Any]]:
    """Capture exactly what GET /stream?mode=cached&rate=0 sends."""
    from signalfire.server import cached_stream

    events: list[dict[str, Any]] = []
    async for chunk in cached_stream(rate=0):
        # Each chunk is one complete "event: ...\ndata: ...\n\n" frame.
        for frame in chunk.split("\n\n"):
            if frame.strip():
                events.append(parse_sse_frame(frame))
    return events


def build_frontend() -> None:
    node_dir, npm_cmd = find_node()
    env = os.environ.copy()
    env["PATH"] = str(node_dir) + os.pathsep + env.get("PATH", "")
    print(f"Building static frontend into {STATIC_DIST} ...")
    subprocess.run([*npm_cmd, "install", "--no-audit", "--no-fund"], cwd=WEB, env=env, check=True)
    subprocess.run([*npm_cmd, "run", "build:static"], cwd=WEB, env=env, check=True)


def write_data(events: list[dict[str, Any]]) -> None:
    from scripts.sync_prompt import OUT_PATH as PROMPT_PATH, build_prompt
    from signalfire.quiz import build_quiz
    from signalfire.server import specific_stats

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "events.json").write_text(
        json.dumps(events, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    for name in ("benchmark.json", "config.json", "routing.json", "generalization.json", "speed.json"):
        src = RESULTS / name
        if not src.exists():
            raise SystemExit(f"{src} not found")
        (DATA_DIR / name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    (DATA_DIR / "specific_stats.json").write_text(
        json.dumps(specific_stats(), indent=2), encoding="utf-8"
    )
    summary_md = RESULTS / "summary.md"
    (DATA_DIR / "summary.md").write_text(
        summary_md.read_text(encoding="utf-8") if summary_md.exists() else "", encoding="utf-8"
    )
    # "You vs SignalFire" quiz data (20 posts, 5 truly urgent, fixed seed).
    quiz = build_quiz()
    (DATA_DIR / "quiz.json").write_text(
        json.dumps(quiz, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"Wrote {DATA_DIR / 'quiz.json'}: {quiz['size']} posts, {quiz['urgent_true']} truly urgent")

    # "Try a post" serverless function + locked prompt (same constants as Python).
    api_dir = STATIC_DIST / "api"
    api_dir.mkdir(parents=True, exist_ok=True)
    prompt = build_prompt()
    PROMPT_PATH.write_text(json.dumps(prompt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (api_dir / "prompt.json").write_text(
        json.dumps(prompt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    try_js = ROOT / "serverless" / "try.js"
    (api_dir / "try.js").write_text(try_js.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Wrote {api_dir / 'try.js'} and {api_dir / 'prompt.json'}")

    counts = {}
    for ev in events:
        counts[ev["event"]] = counts.get(ev["event"], 0) + 1
    done = [ev["data"] for ev in events if ev["event"] == "done"][-1]
    bench = json.loads((RESULTS / "benchmark.json").read_text(encoding="utf-8"))["arms"]["A"]
    assert done["messages_in"] == bench["n"] and done["cards"] == bench["board"], (
        f"recorded stream {done} does not match benchmark.json"
    )
    print(
        f"Wrote {DATA_DIR / 'events.json'}: {len(events)} events {counts} "
        f"({done['messages_in']} messages, {done['cards']} cards)"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-build", action="store_true")
    args = parser.parse_args()
    if not args.skip_build:
        build_frontend()
    try:
        events = asyncio.run(record_stream())
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    write_data(events)
    print(f"Static demo ready in {STATIC_DIST}")


if __name__ == "__main__":
    main()
