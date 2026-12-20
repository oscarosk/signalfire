"""One-command demo: build what is missing, then serve the cached replay.

- Builds results/replay.jsonl if it is missing, joining the committed
  results/replay_public.jsonl with the HumAID test split (no API key needed;
  run scripts/get_data.py first).
- Builds the frontend (web/dist) if it is missing: npm install + npm run build.
- Starts uvicorn in cached mode on http://127.0.0.1:8000 (SSE + /api/summary +
  the built board).

Works on Windows without make:

    python scripts/demo.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.make_replay import MissingDataError, ensure_replay  # noqa: E402

REPLAY = ROOT / "results" / "replay.jsonl"
DIST = ROOT / "web" / "dist"
WEB = ROOT / "web"
HOST = "127.0.0.1"
PORT = 8000


def find_node() -> tuple[Path, list[str]]:
    """Return (node dir, npm command prefix), falling back to a bundled Node."""
    node = shutil.which("node")
    if node is None:
        for candidate in (
            Path.home() / ".local" / "share" / "nexus" / "node" / "node.exe",
            Path("C:/Program Files/nodejs/node.exe"),
        ):
            if candidate.exists():
                node = str(candidate)
                break
    if node is None:
        raise SystemExit(
            "Node.js not found: install Node.js or put node on PATH, then rerun scripts/demo.py"
        )
    node_path = Path(node)
    node_dir = node_path.parent
    npm_cli = node_dir / "node_modules" / "npm" / "bin" / "npm-cli.js"
    if npm_cli.exists():
        return node_dir, [str(node_path), str(npm_cli)]
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if npm is None:
        raise SystemExit("npm not found next to node; install Node.js with npm")
    return node_dir, [npm]


def build_frontend() -> None:
    node_dir, npm_cmd = find_node()
    env = os.environ.copy()
    env["PATH"] = str(node_dir) + os.pathsep + env.get("PATH", "")
    print(f"Building frontend in {WEB} ...")
    subprocess.run([*npm_cmd, "install", "--no-audit", "--no-fund"], cwd=WEB, env=env, check=True)
    subprocess.run([*npm_cmd, "run", "build"], cwd=WEB, env=env, check=True)


def main() -> None:
    try:
        if not REPLAY.exists():
            print("results/replay.jsonl missing; rebuilding it from replay_public.jsonl + HumAID data ...")
        ensure_replay()
    except MissingDataError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    if not DIST.exists():
        build_frontend()
    print(f"SignalFire demo (cached mode): http://{HOST}:{PORT}/")
    import uvicorn

    uvicorn.run("signalfire.server:app", host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
