"""Build the keyless static demo (web/static-dist, git-ignored) and deploy it
to Vercel with the Vercel CLI.

    python scripts/deploy_static.py [--skip-build] [--prod]

- Runs scripts/make_static.py (unless --skip-build).
- Finds the Vercel CLI (installing it with npm if needed).
- Runs ``vercel login`` if you are not logged in yet.
- Deploys web/static-dist and prints the deployment URL.

No API keys or server are needed by the deployed site: it plays the recorded
event file in the browser and reads summary JSON files.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.demo import find_node  # noqa: E402

WEB = ROOT / "web"
STATIC_DIST = WEB / "static-dist"
PROJECT_NAME = "signalfire-demo"
PUBLIC_URL = "https://signalfire-triage.vercel.app"


def find_vercel(node_dir: Path) -> list[str] | None:
    """Return the command prefix to run the Vercel CLI, or None if missing."""
    exe = "vercel.cmd" if os.name == "nt" else "vercel"
    local = node_dir / exe
    if local.exists():
        return [str(local)]
    found = shutil.which("vercel")
    if found:
        return [found]
    return None


def run(cmd: list[str], *, env: dict[str, str], cwd: Path | None = None, check: bool = True):
    print("+", " ".join(cmd))
    return subprocess.run(cmd, cwd=cwd, env=env, check=check, text=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--prod", action="store_true", default=True,
                        help="production deployment (default)")
    parser.add_argument("--preview", dest="prod", action="store_false")
    args = parser.parse_args()

    node_dir, npm_cmd = find_node()
    env = os.environ.copy()
    env["PATH"] = str(node_dir) + os.pathsep + env.get("PATH", "")

    if not args.skip_build:
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "make_static.py")],
            cwd=ROOT, env=env, check=True,
        )
    if not (STATIC_DIST / "index.html").exists() or not (STATIC_DIST / "data" / "events.json").exists():
        raise SystemExit(f"{STATIC_DIST} is incomplete; run scripts/make_static.py first")

    vercel = find_vercel(node_dir)
    if vercel is None:
        print("Vercel CLI not found; installing it with npm ...")
        subprocess.run([*npm_cmd, "install", "-g", "vercel", "--no-audit", "--no-fund"],
                       cwd=WEB, env=env, check=True)
        vercel = find_vercel(node_dir)
        if vercel is None:
            raise SystemExit("could not find the Vercel CLI after installing it")

    whoami = subprocess.run([*vercel, "whoami"], env=env, text=True, capture_output=True)
    if whoami.returncode != 0 or "Logged out" in (whoami.stdout + whoami.stderr):
        print("Not logged in to Vercel; starting `vercel login` (sign in in the browser) ...")
        subprocess.run([*vercel, "login"], env=env, check=True)
        whoami = subprocess.run([*vercel, "whoami"], env=env, text=True, capture_output=True)
        if whoami.returncode != 0:
            raise SystemExit("still not logged in to Vercel")
    print(f"Vercel account: {whoami.stdout.strip()}")

    cmd = [
        *vercel, "deploy", str(STATIC_DIST),
        "--project", PROJECT_NAME, "--create-if-missing",
        "--yes", "--json",
    ]
    if args.prod:
        cmd.append("--prod")
    result = subprocess.run(cmd, env=env, text=True, capture_output=True)
    if result.returncode != 0:
        sys.stderr.write(result.stdout)
        sys.stderr.write(result.stderr)
        raise SystemExit(f"vercel deploy failed with exit code {result.returncode}")

    url = None
    try:
        data = json.loads(result.stdout)
        url = data.get("url") or data.get("deployment", {}).get("url")
        if data.get("deployment") and data["deployment"].get("readyState"):
            pass
    except json.JSONDecodeError:
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("https://"):
                url = line
    if url and not url.startswith("http"):
        url = "https://" + url
    if not url:
        sys.stderr.write(result.stdout)
        sys.stderr.write(result.stderr)
        raise SystemExit("deployed, but could not read the deployment URL")
    print(f"Deployed: {url}")
    print(f"Short public alias: {PUBLIC_URL} (project domain, follows production deployments)")
    print("Run the e2e test against it with:")
    print(f'  cd web && DEMO_URL="{PUBLIC_URL}" npm run e2e')


if __name__ == "__main__":
    main()
