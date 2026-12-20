# SignalFire

[![CI](https://github.com/oscarosk/signalfire/actions/workflows/ci.yml/badge.svg)](https://github.com/oscarosk/signalfire/actions/workflows/ci.yml)
![tests](https://img.shields.io/badge/tests-31%20py%20passed%20%C2%B7%208%20skipped%20%C2%B7%209%20node-brightgreen)

**Triage for a live stream of disaster messages:** fast open models read everything, urgent or uncertain posts get a second opinion and a Claude review, and a human confirms every card.

**Live demo:** <https://signalfire-triage.vercel.app> — press **Start replay**, toggle **Human labels**, open the **Report card**. Then try [**You vs SignalFire**](https://signalfire-triage.vercel.app/you-vs-signalfire.html) (20 posts, 60 seconds, no keys) and [**Try a post**](https://signalfire-triage.vercel.app/try.html) (classify your own text with the locked first pass via a serverless function; limits are best effort per server instance and the demo runs on a capped demo key).

**Judges: use the live link — no setup.** **Local demo: no keys needed.**

Windows (PowerShell):

```powershell
git clone https://github.com/oscarosk/signalfire.git; cd signalfire
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts/get_data.py
.venv\Scripts\python scripts/demo.py
```

macOS / Linux:

```bash
git clone https://github.com/oscarosk/signalfire.git && cd signalfire
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/get_data.py
.venv/bin/python scripts/demo.py
```

Open <http://127.0.0.1:8000>. `scripts/get_data.py` downloads the public HumAID splits from Hugging Face (no key; same files as `scripts/get_data.sh`). `scripts/demo.py` rebuilds the git-ignored `results/replay.jsonl` from the committed `results/replay_public.jsonl` plus that data, builds the frontend if missing (needs Node.js 20+ on PATH), and serves the cached replay. If the data is missing it prints the one command to run instead of a traceback.

**Running the benchmark yourself** (arms A–D, about 10 minutes) needs Fireworks and Anthropic keys: `cp .env.example .env` and fill in `FIREWORKS_API_KEY` and `ANTHROPIC_API_KEY`. It makes paid API calls (about $5 at public list prices).

![SignalFire board replay](docs/demo.gif)

*Board replay recorded from the live demo at 1280×720 (Kerala floods 2018 test split, 1,582 posts, arm A).*

## For judges

| Criterion | Weight | Where to look |
|---|---|---|
| **User value** | 40% | Relief coordinators and helpline teams get a ranked, human-checked board from a firehose of posts: **164/189** true urgent posts on the board while a human reads only **22.3%** of the feed, median **1.3 s** to flag, est. **$1.14 per 1,000 posts** ([results/summary.md](results/summary.md)). Recall first: the safety net, routing rule and fail-safe are plain code, so a model failure never silently drops a post: it goes to the Needs human check lane ([tests/test_pipeline.py](tests/test_pipeline.py)). On the same 600 posts, SignalFire put as many urgent posts on the board as Claude alone (67/75) with fewer posts to read (23.3% vs 26.7%) at about half the cost ($1.10 vs $2.09 per 1,000). Generalizes untouched to Cyclone Idai 2019: **106/118** urgent on board at **28.2%** read ([results/generalization.json](results/generalization.json)). |
| **Technical execution** | 30% | Locked two-pass pipeline on Nexus Auto + Claude reviewer ([signalfire/pipeline.py](signalfire/pipeline.py), [signalfire/classify.py](signalfire/classify.py)); prompt-cached prefix; full per-call accounting; measured speed comparison of Ultra-fast vs standard DeepSeek ([results/speed.json](results/speed.json)); Auto serving-model counts ([results/routing.json](results/routing.json)); 39 pytest tests and 9 serverless-function tests with green CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)); on a fresh clone or in CI 31 pytest tests pass and 8 are skipped — the 8 need the HumAID data and rebuilt replay (`scripts/get_data.py` then `scripts/demo.py`), after which all 39 pass; reproducible benchmark scripts ([bench/](bench/)). |
| **Presentation** | 25% | Keyless static board at <https://signalfire-triage.vercel.app>: replay of the real run, urgency-based human-label chips, specific-first lanes, routing-path detail panel, report card, 1280×720 layout checked by a headless end-to-end test ([web/e2e/e2e.mjs](web/e2e/e2e.mjs)). |
| **Documentation** | 5% | This README, the five-minute [JUDGE.md](JUDGE.md) path, [SPEC.md](SPEC.md), [results/summary.md](results/summary.md), and `python scripts/check_judge.py`, which runs pytest and checks every headline number in this README against `results/`. |

## The problem

On 26 August 2026 a flash flood and debris flow swept down the Bhote Koshi river in Rasuwa district, Nepal; NDRRMA's update as of 11:00 on 6 September reported 1,341 bodies recovered and 4,996 people on the missing list ([ADRC report](https://www.adrc.asia/publications/disaster_report/pdf/2026/ADRC_FL_NPL_Rasuwa_20260826_EN.pdf)). During a disaster, requests for boats, food, medicine and missing people are buried in a firehose of sympathy, news and noise. We measured on HumAID's **Kerala floods 2018** (and Cyclone Idai 2019) because labelled data exists there and not yet for the 2026 Nepal flood.

**Who it's for:** relief coordinators and helpline teams who need to see urgent requests fast and verify every card before acting.

## Results

Cost figures are estimates from public list prices (`bench/prices.json`), including published cached-input rates.

### Kerala floods 2018 — full test split (1,582 posts, 189 true urgent)

Locked configuration (prompt `cat-v2`, threshold 0.6, routing rule (a), Claude reviewer on), tuned on the Kerala dev split only.

- **164/189** true urgent (P1) posts on the board; **22.3%** of all posts sent to a human (353/1,582); median **1.3 s** to flag (p95 4.1 s); est. **$1.14 per 1,000 posts**.
- P1 recall **0.857 (162/189)**, P1 precision **0.475**, 0 model errors.
- The 164 true P1 posts on the board are 46% of the 353 cards; the rest are the cost of recall-first triage (see Limits).

### Same-subset comparison — the same 600 posts (seed 42, 75 true urgent)

| arm | method | P1 recall | P1 on board | board load | est. $/1k |
|---|---|---|---|---|---|
| A | SignalFire full pipeline | 0.893 (67/75) | 0.893 (67/75) | 0.233 | **$1.10** |
| B | Claude Sonnet 5.5 alone (batch) | 0.853 (64/75) | 0.893 (67/75) | 0.267 | **$2.09** |
| C | DeepSeek alone, one pass | 0.880 (66/75) | 0.880 (66/75) | 0.228 | **$0.62** |
| D | SignalFire without the Claude reviewer | 0.893 (67/75) | 0.893 (67/75) | 0.228 | $0.87 |

### Cyclone Idai 2019 — untouched generalization test (Mozambique, Zimbabwe, Malawi; 779 posts, 118 true urgent)

Same locked pipeline and prompt, no tuning, no new examples:

- **106/118** true urgent posts on the board (**89.8%**); **28.2%** of posts read (220/779); median 1.3 s; est. **$1.08 per 1,000**.
- **Honest note:** DeepSeek alone (arm C) matched SignalFire's P1 recall on Idai (105/118) at half the cost ($0.54 per 1,000), with lower latency (median 1.1 s vs 1.3 s, p95 1.8 s vs 3.6 s). The extra stages are **insurance**, not a recall boost on every event: on Kerala they added 4 urgent posts to the board over the no-reviewer arm (164 vs 160), and the Claude reviewer fixed 3 true urgent posts while losing 0.

All tuning used the Kerala **dev** split only; both test splits (Kerala and Idai) were never used for any prompt, threshold or routing choice.

### Fireworks Ultra-fast — speed and cost (3 runs × 100 Kerala test posts, seeds 42, 7, 123, same prompt)

| model | median latency, 3 runs (range) | p95, 3 runs (range) | est. $/1k, 3 runs (range) |
|---|---|---|---|
| `deepseek-v4p1-flash-1214-ultrafast` | **763–806 ms** (runs: 806 / 763 / 779 ms) | **1,160–1,302 ms** (runs: 1,160 / 1,302 / 1,283 ms) | **$0.444–$0.467** (runs: $0.467 / $0.444 / $0.460) |
| `deepseek-v4p1-flash-1214` (standard) | **1,622–1,704 ms** (runs: 1,622 / 1,704 / 1,650 ms) | **2,391–3,111 ms** (runs: 2,391 / 2,757 / 3,111 ms) | **$0.151–$0.198** (runs: $0.151 / $0.178 / $0.198) |

Agreement across the 300 sampled posts: same category **279/300**, same P1 urgency **293/300** (`possibly_urgent` 294/300); 0 errors in every run. Ultra-fast is ~2× faster (medians 763–806 ms vs 1,622–1,704 ms) for ~2.5–3× the price, with the same P1 urgency call on 293 of the 300 sampled posts.

### Models Nexus Auto chose (arm A, Kerala test, 2,301 calls)

| stage | calls | serving models (response `model` field) |
|---|---|---|
| First pass (Auto, low effort) | 1,582 | deepseek-v4p1-flash-1214-ultrafast 1,562 · kimi-k3p1-pro-ultrafast 13 · glm-5p3 6 · deepseek-v4p1-flash-1214 1 |
| Escalation (Auto, high effort) | 531 | deepseek-v4p1-flash-1214-ultrafast 530 · kimi-k3p1-pro-ultrafast 1 |
| Claude reviewer (Anthropic API) | 188 | claude-sonnet-5-5 188 |

## How it works

```mermaid
flowchart LR
    P[Post] --> C[Clean: HTML unescape, strip URLs and handles]
    C --> F[First pass: Nexus Auto, low effort<br/>1,582 calls]
    F --> S{Safety net: plain-code keywords<br/>stranded, rescue, SOS, phone numbers, ...}
    S -->|any trigger| E[Escalation: Nexus Auto, high effort<br/>531 posts escalated]
    F -->|also: low confidence, P1, possibly urgent| E
    S -->|no trigger and confident| R
    E --> V{Urgent-looking but not P1?<br/>safety net fired or possibly_urgent}
    V -->|yes| CR[Claude reviewer: claude-sonnet-5-5<br/>188 calls, fixed 3 urgent, lost 0]
    V -->|no| R[Routing rule a: board if P1,<br/>excluded category, or low confidence]
    CR --> R
    R -->|353 posts, 164 of 189 true urgent| B[Human board]
    R -->|stored and searchable| T[Store]
    F -.->|error after retries| X[Fail-safe: Needs human check lane<br/>reason: model error]
    E -.->|error after retries| X
    CR -.->|error after retries| X
```

| Stage | Code | Measured effect on the Kerala test run |
|---|---|---|
| Clean | `pipeline.clean` | Strips URLs and `@handles`, unescapes HTML; handles and URLs never reach a model or the screen. |
| First pass | `FireworksClassifier` on `auto`, low effort | Classifies all 1,582 posts; 2,092 of 2,301 total calls (91%) served by DeepSeek Ultra-fast. |
| Safety net | `SAFETY_NET_PATTERNS` | Keyword/regex triggers force escalation whatever the first pass said; 531 posts escalated (33.6%). |
| Escalation | same classifier, high effort | Reconsiders the first answer with the post and the first answer as context. |
| Claude reviewer | `ClaudeReviewer` | 188 calls; changed the category on 19 posts, fixed 3 true urgent posts, lost 0. |
| Routing | `route`, rule (a) | 353 posts to the board (22.3% read), 164/189 true urgent on the board. |
| Fail-safe | `Pipeline.process` | Any failed model call routes to **Needs human check**; 0 model errors in the Kerala and Idai runs, covered by tests. |

## Plain code has the last word on safety

The safety net, the routing rule and the fail-safe are plain Python, not model judgement. A model error after retries sends the post to the **Needs human check** lane with reason "model error" — never to the bin — and it stays in every denominator. Recall-first triggers escalate even when a confident first pass said otherwise. Covered by [tests/test_pipeline.py](tests/test_pipeline.py) and [tests/test_classify.py](tests/test_classify.py); run `pytest` or see CI.

## How Nexus was used

SignalFire was built entirely in Claude Code through Fireworks Nexus. At runtime, Nexus Auto chooses the serving model: Auto served **92%** of calls on open models, almost all DeepSeek Ultra-fast (2,092 of 2,301 calls); the optional Claude reviewer is called directly through the Anthropic API.

## Five-minute judge path

See [JUDGE.md](JUDGE.md): open <https://signalfire-triage.vercel.app> → **Start replay** → **Human labels** → **Report card**; or clone and run `python scripts/demo.py`. `python scripts/check_judge.py` runs pytest and checks the key numbers in `results/` against this README, printing a pass/fail table.

## Limits

- **46% of board cards are truly urgent** (164/353). That is deliberate: recall first, so the board over-includes rather than dropping an urgent post; a coordinator skims 22.3% of the feed instead of 100%.
- **25 Kerala urgent posts did not reach the board**: 7 request-vs-relief-effort confusions, 16 likely label-noise cases, 2 death-toll news inside sympathy posts (grouped in [results/summary.md](results/summary.md)).
- **Label noise:** some HumAID labels disagree with the stated rules (e.g. supplies reported as already provided labelled as requests).
- **English only:** the prompt and few-shot examples are English; `dont_know_cant_judge` is defined as irrelevant or non-English, but the Kerala (train, dev and test) and Cyclone Idai test splits contain no posts with that label (the model predicted it once on Kerala test, routed to the board as an excluded category), so non-English handling is not evaluated.
- **Replay, not live social media:** the demo replays recorded model outputs; the live pipeline mode needs API keys and is for local use. No social media APIs are connected.

## Data credit, licence and disclosure

Posts come from **HumAID** — Alam, F., Ofli, F., and Imran, M. (2021), *HumAID: Human-Annotated Disaster Incidents Data from Twitter*, ICWSM 2021 — <https://crisisnlp.qcri.org/humaid_dataset>, **CC BY-NC-SA 4.0**. This is a non-commercial research demo; dataset files are downloaded locally (`scripts/get_data.sh`), git-ignored and **not redistributed in this repository**. The static demo replays recorded outputs from those posts with attribution on the page.

Code licence: MIT. **AI disclosure:** built with Claude Code through Fireworks Nexus.

## How to verify our claims

Everything here can be checked without API keys:

1. **Recompute the Kerala headline numbers.** Run `python scripts/get_data.py` (public HumAID download, no key), then `python scripts/recompute.py`. It joins the committed `results/replay_public.jsonl` (every replay field except post text) with the HumAID test labels and recomputes every arm A number in `results/benchmark.json` — recall, precision, board load, latency, calls, serving models, tokens, cost estimate, Claude reviewer calls/fixed/lost, specific-P1 counts and missed urgent posts — printing a match/mismatch table (36/36 match). `python scripts/check_judge.py` runs this plus pytest and the README number checks.
2. **Dev-split tuning evidence.** `results/dev_eval_summary.json` holds the dev-split evaluation metrics (thresholds 0.6, 0.7, 0.8 and 0.9, both routing rules, escalation/safety-net shares, reviewer effects, tokens and costs; metrics only, no post text) from `bench/dev_eval.py --split dev` on the 814 dev messages. The dev split was used for prompt work and threshold choice only.
3. **Lock timeline from git history.** Commits `387d721` (2026-12-19 20:40 +0530) and `5283679` (2026-12-19 21:05 +0530) added the cached dev evaluation and prompt cat-v2. Commit `313d1e4` (2026-12-20 00:59:49 +0530) added `results/config.json` (prompt cat-v2, threshold 0.6, rule (a), reviewer on; "Locked before running the Kerala test split") together with the first `results/benchmark.json` (arms A–D) in the same commit, so git cannot order those two files within it; `git log -- results/config.json` shows only `313d1e4` — the locked config file was never edited afterwards (later commits only re-priced cached tokens in `2202c97`, added derived comparisons in `a7987fe`, and changed the board).
4. **Cyclone Idai was run once with the locked config.** `results/generalization.json` was produced by `bench/generalize.py --event cyclone_idai_2019` with that same locked configuration (committed in `ecca89d`, 2026-12-21 03:52 +0530) and the test split was never used for tuning.
5. **Speed.** `results/speed.json` holds three independent runs (seeds 42, 7, 123) with per-run values and ranges; `python bench/speed.py` reruns it (needs API keys).

## Use it in a real operation

For helpline teams and WhatsApp exports: export your messages to a CSV with a column of post text (for example a WhatsApp Business chat export or your helpline spreadsheet, one row per message, with an optional `id` and `timestamp` column), then run the locked pipeline over it:

```bash
pip install -r requirements.txt
export FIREWORKS_API_KEY=...        # and ANTHROPIC_API_KEY=... for the locked Claude reviewer
python -m signalfire.triage messages.csv --out messages.triaged.csv
```

- The text column is auto-detected (`text`, `tweet_text`, `message`, `content` or `body`); override with `--text-col name`.
- The output CSV keeps your original columns (including the raw text) and adds **clean_text, lane, priority, need, place, people, contact, reason, model** (plus `route`, `model_error`, `latency_ms`), and one summary line is printed (urgent count, posts on the board, model errors, estimated cost).
- Same locked configuration as the benchmark (`results/config.json`: prompt `cat-v2`, threshold 0.6, routing rule (a), Claude reviewer on when the Anthropic key is set).
- `clean_text` is the cleaned text (handles and URLs stripped) sent to the model; the original text column is left untouched. Post text is sent to the Fireworks API (and Anthropic for reviewed posts) for classification and is not stored anywhere except the output CSV you choose.
- Exit codes: **0** success; **2** missing `FIREWORKS_API_KEY` or bad input (friendly message, no traceback); **3** at least one row had a model error — the CSV is still written with a brief reason in `model_error` (no provider JSON) and a loud warning is printed.
- A sample CSV of 10 **made-up** messages is in [examples/sample_messages_invented.csv](examples/sample_messages_invented.csv); every row is marked as an invented example, not from HumAID.

## Development

With `make` (macOS, Linux, or Git Bash on Windows):

```bash
make setup          # venv + pip install (includes pytest) + npm install
make data           # download HumAID splits via scripts/get_data.py; data/ is git-ignored
make bench          # needs keys in .env: arm A/B/C/D on Kerala test (~10 min, ~$5)
make replay         # rebuild results/replay.jsonl from replay_public.jsonl + data (no key)
python scripts/demo.py   # build if missing, serve cached replay on http://127.0.0.1:8000
pytest              # unit tests (6 need data/ + replay.jsonl; skipped otherwise)
```

Without `make` (Windows), use the commands at the top of this README: `python -m venv .venv`, `.venv\Scripts\python -m pip install -r requirements.txt`, `.venv\Scripts\python scripts/get_data.py`, `.venv\Scripts\python scripts/demo.py`.

`python scripts/routing.py` rebuilds `results/routing.json` from the arm A run records. `python bench/generalize.py --event cyclone_idai_2019` runs the generalization benchmark. `python bench/speed.py` runs the Ultra-fast vs standard comparison. `python scripts/make_static.py` builds the keyless static demo into `web/static-dist/` (git-ignored); `python scripts/deploy_static.py` builds and deploys it to Vercel. The deployed site also serves the **Try a post** serverless function (`serverless/try.js`): the page warms the function with a cheap GET ping on open, limits are 10 tries per IP per hour and 500 per day, best effort per warm server instance (a cold start resets the counters), the demo runs on a capped demo key, and post text is sent to Fireworks for classification and not stored or logged.
