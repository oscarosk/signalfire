"""Download the HumAID event splits used by SignalFire into data/ (git-ignored).

Python equivalent of scripts/get_data.sh for machines without bash. Public
Hugging Face download, no API key needed. Files are not redistributed in the
repository.

    python scripts/get_data.py
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "https://huggingface.co/datasets/QCRI/HumAID-events/resolve/main"
DATA_DIR = ROOT / "data"

TARGETS = [
    ("kerala_floods_2018", "train"),
    ("kerala_floods_2018", "dev"),
    ("kerala_floods_2018", "test"),
    ("cyclone_idai_2019", "test"),
]


def fetch(event: str, split: str, data_dir: Path = DATA_DIR) -> Path:
    dest = data_dir / event / f"{split}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        print(f"Already have {dest}")
        return dest
    url = f"{BASE_URL}/{event}/{split}.json"
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "signalfire-get-data"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = resp.read()
            json.loads(data)  # fail early on an error page
            dest.write_bytes(data)
            print(f"Fetched {event}/{split}.json ({len(data):,} bytes)")
            return dest
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise SystemExit(f"error: could not download {url}: {last_error}")


def main() -> int:
    for event, split in TARGETS:
        fetch(event, split)
    print(f"Done. Files are in {DATA_DIR / 'kerala_floods_2018'} and {DATA_DIR / 'cyclone_idai_2019'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
