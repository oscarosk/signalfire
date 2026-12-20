# SignalFire

[![CI](https://github.com/oscarosk/signalfire/actions/workflows/ci.yml/badge.svg)](https://github.com/oscarosk/signalfire/actions/workflows/ci.yml)
![tests](https://img.shields.io/badge/tests-25%20passed-brightgreen)

Triage for a live stream of disaster messages. Fast open models read everything; urgent or uncertain messages get a second opinion; a human confirms every card. Built for the Fireworks Ultra-fast Buildathon (Indie track, Nexus Auto open + closed). See [SPEC.md](SPEC.md) for the full build spec and [results/summary.md](results/summary.md) for the benchmark numbers.

## Results

- **Kerala floods 2018 (test, 1,582 posts):** locked pipeline arm A reaches P1 recall **0.857 (162/189)** and P1 on board **0.868 (164/189)** at 0.223 board load, est. **$1.14 per 1,000 posts**; on the 600-post subset shared with Claude-only arm B it matches B on P1 on board (0.893) with higher recall (0.893 vs 0.853).
- **Generalization — Cyclone Idai 2019 (test, 779 posts):** same locked pipeline and no tuning: arm A P1 recall **0.890 (105/118)**, P1 on board **0.898 (106/118)**, est. **$1.084 per 1,000**; DeepSeek alone (arm C) recall **0.890 (105/118)** at est. **$0.538 per 1,000**. Details in [results/generalization.json](results/generalization.json) and [results/summary.md](results/summary.md).
- **Ultra-fast vs standard DeepSeek (`results/speed.json`):** on 100 Kerala test posts (seed 42), ultra-fast median **781 ms** / p95 **1326 ms** vs standard **1539 ms** / **2482 ms**; categories agree on 95/100 answers (P1 urgency 100/100); est. **$0.435** vs **$0.176** per 1,000.
- **Nexus Auto routing (`results/routing.json`):** arm A made 2,301 calls — 1,582 first pass (1,562 DeepSeek ultra-fast, 13 Kimi K3.1 Pro, 6 GLM 5.3, 1 DeepSeek standard), 531 escalation (530 DeepSeek ultra-fast, 1 Kimi), 188 Claude Sonnet 5.5 reviewer calls.

Cost figures are estimates from public list prices (`bench/prices.json`).

## Quick start

```bash
make setup          # venv + pip install + npm install
make data           # download HumAID Kerala (and Cyclone Idai test) splits; data/ is git-ignored
make bench          # arm A/B/C/D on Kerala test + build results/replay.jsonl
python scripts/demo.py   # build if missing, serve cached replay on http://127.0.0.1:8000
```

`python scripts/routing.py` rebuilds `results/routing.json` from the arm A run records.
`python bench/generalize.py --event cyclone_idai_2019` runs the generalization benchmark.

## Static demo (no keys, no server)

`python scripts/make_static.py` builds a keyless static copy of the board into `web/static-dist/` (git-ignored): it records exactly what the cached `/stream` sends into `data/events.json`, copies the summary data as JSON files, hides Live mode and adds the HumAID attribution footer. `python scripts/deploy_static.py` builds it and deploys the folder to Vercel with the Vercel CLI.

## Tests and CI

`pytest` runs the unit tests; tests that need the dataset or replay files are skipped in CI, which runs pytest and the frontend build on every push (`.github/workflows/ci.yml`). `cd web && DEMO_URL=<url> npm run e2e` drives the board headless against the local server or the static deployment.

Posts come from HumAID (Alam et al., 2021), CC BY-NC-SA 4.0; this is a non-commercial research demo and the dataset files are never committed.
