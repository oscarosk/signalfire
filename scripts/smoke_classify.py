"""Live smoke test: 5 Kerala dev messages (2 P1, 3 not) at low and high effort.

Run from the repo root:  python scripts/smoke_classify.py
Requires FIREWORKS_API_KEY in .env. Keys are never printed.
"""

from __future__ import annotations

import asyncio
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from signalfire.classify import FireworksClassifier
from signalfire.data import load_split

URL_RE = re.compile(r"https?://\S+|www\.\S+")
HANDLE_RE = re.compile(r"@\w+")


def clean(text: str) -> str:
    text = html.unescape(text)
    text = URL_RE.sub("", text)
    text = HANDLE_RE.sub("", text)
    return " ".join(text.split())


async def main() -> None:
    dev = load_split("dev")
    urgent = [m for m in dev if m.priority == "P1"][:2]
    other = [m for m in dev if m.priority != "P1"][:3]
    sample = urgent + other

    async with FireworksClassifier(max_concurrency=5) as client:
        for effort in ("low", "high"):
            print(f"\n=== effort={effort} ===")
            results = await asyncio.gather(
                *(client.classify(clean(m.text), effort=effort) for m in sample),
                return_exceptions=True,
            )
            for m, out in zip(sample, results):
                print(f"\n{m.tweet_id} | true={m.label} ({m.priority})")
                print(f"  text: {clean(m.text)[:100]}")
                if isinstance(out, Exception):
                    print(f"  ERROR: {out}")
                    continue
                r, rec = out.result, out.record
                print(
                    f"  category={r.category} (lane={r.lane}, priority={r.priority}) "
                    f"confidence={r.confidence:.2f} "
                    f"possibly_urgent={r.possibly_urgent} model={rec.model} "
                    f"latency_ms={rec.latency_ms:.0f} tokens={rec.input_tokens}/{rec.output_tokens}"
                )
                print(f"  reason: {r.reason}")


if __name__ == "__main__":
    asyncio.run(main())
