# Judge's five-minute path

## Option A — live demo (no install, no keys)

Open **<https://signalfire-triage.vercel.app>**.

1. Press **Start replay**. The board replays the locked pipeline's real run on the HumAID Kerala 2018 test split (1,582 posts, 353 cards). Counters end at the benchmark numbers: 1,582 posts, 353 cards, 22.3% sent to a human, 1.3 s median to flag, $1.80 est. cost.
2. Toggle **Human labels**. Each card shows its HumAID label in plain language with an urgency chip: teal "urgent ✓" when human and pipeline agree, outlined grey when the human label is not urgent, neutral grey for disagreements between urgent labels. The "Truly urgent caught" counter ends at 164 / 189.
3. Click any card to see its full **routing path** (first pass, safety net, escalation, Claude review, final decision, per-call model/tokens/latency).
4. Press **Report card** for the full-test headline, the same-600 comparison, the Cyclone Idai generalization summary, the Ultra-fast speed numbers and the models Nexus Auto chose.

5. From the top bar, open **You vs SignalFire**: mark 20 Kerala test posts urgent or not urgent within 60 seconds and see your calls beside SignalFire's recorded decisions and the human labels (static, no keys).
6. From the top bar, open **Try a post**: type up to 400 characters and classify it with the locked first pass, safety net and routing through Fireworks Auto (serverless function, Claude reviewer off; 10 tries per IP per hour, 500 a day).

The board page is a static replay: recorded model outputs played in the browser, no server and no model called. The footer carries the HumAID attribution.

## Option B — run locally

```bash
git clone https://github.com/oscarosk/signalfire.git && cd signalfire
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # or .venv/bin/pip on macOS/Linux
python scripts/demo.py
```

Open <http://127.0.0.1:8000>. `scripts/demo.py` builds `results/replay.jsonl` from the cached arm A run and the frontend if missing, then serves the cached replay. It needs no API keys.

## Verify the numbers yourself

```bash
python scripts/check_judge.py
```

This runs `pytest` and checks the headline numbers in `results/` against this README (`benchmark.json`, `generalization.json`, `speed.json`, `routing.json`), printing a pass/fail table. It needs the Python dependencies installed but no API keys and no dataset (tests that need dataset/replay files are skipped when those files are absent, as in CI).

## What to look at in the repo

| What | Where |
|---|---|
| Locked configuration and why | [results/config.json](results/config.json), [results/summary.md](results/summary.md) |
| Pipeline and safety net | [signalfire/pipeline.py](signalfire/pipeline.py) |
| Model client, prompt, Claude reviewer | [signalfire/classify.py](signalfire/classify.py) |
| Benchmark runner (arms A/B/C/D) | [bench/run.py](bench/run.py) |
| Generalization and speed runs | [bench/generalize.py](bench/generalize.py), [bench/speed.py](bench/speed.py) |
| Serving-model routing counts | [scripts/routing.py](scripts/routing.py), [results/routing.json](results/routing.json) |
| Board and static deployment | [web/src/App.tsx](web/src/App.tsx), [scripts/make_static.py](scripts/make_static.py), [scripts/deploy_static.py](scripts/deploy_static.py) |
| Tests and CI | [tests/](tests/), [.github/workflows/ci.yml](.github/workflows/ci.yml) |
