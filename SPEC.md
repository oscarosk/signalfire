# SignalFire: build spec

SignalFire triages a live stream of disaster messages for relief coordinators. Fast open models read everything; urgent or uncertain messages get a second opinion; a human confirms every card. Built for the Fireworks Ultra-fast Buildathon (Indie track, Nexus Auto open + closed).

## Non-negotiables

- All model calls in the product go to the Fireworks chat completions API with model `auto` (Nexus Auto), except the optional Claude reviewer stage (Claude Sonnet 5.5 directly through the Anthropic API) and the arm B and arm C baselines in the benchmark.
- Recall first: a message that might be urgent is never dropped by a model alone. When unsure, escalate or send it to the board.
- Never commit dataset files. `data/` and `.env` are git-ignored. Data is fetched by `scripts/get_data.sh`.
- Never show usernames or handles. Strip `@handles` and URLs before display and before model calls.
- Every reported number comes from a real run. Cost figures are estimates from public list prices and must be labeled as estimates.

## Data

HumAID event-wise data from the official QCRI copy on Hugging Face: `https://huggingface.co/datasets/QCRI/HumAID-events/resolve/main/<event>/<split>.json` with event `kerala_floods_2018` and splits `train`, `dev`, `test`. (The original site crisisnlp.qcri.org was unreachable on 19 Dec 2026.) Columns: `tweet_id`, `tweet_text`, `class_label`. License: CC BY-NC-SA 4.0, so cite HumAID, keep the project non-commercial, and never redistribute the files; `scripts/get_data.sh` downloads them.

Verified counts for Kerala 2018: train 5,588, dev 814, test 1,582. Test P1: 117 `requests_or_urgent_needs`, 72 `injured_or_dead_people`, 0 `missing_or_found_people` (189 P1 in total). Tweet IDs decode to August 2018 timestamps (`(id >> 22) + 1288834974657` ms since epoch); use them to replay in chronological order.

Kerala has no missing-or-found posts. The `missing_found` lane stays in the product; to evaluate it, use the test splits of `california_wildfires_2018` (36) and `maryland_floods_2018` (28), reported separately.

| HumAID label | Lane | Priority |
| --- | --- | --- |
| requests_or_urgent_needs | urgent_request | P1 |
| missing_or_found_people | missing_found | P1 |
| injured_or_dead_people | injured | P1 |
| displaced_people_and_evacuations | other_p2 | P2 |
| infrastructure_and_utility_damage | other_p2 | P2 |
| rescue_volunteering_or_donation_effort | other_p2 | P2 |
| caution_and_advice | background | P3 |
| other_relevant_information | background | P3 |
| sympathy_and_support | background | P3 |
| not_humanitarian | background | P3 |
| dont_know_cant_judge | (excluded from scoring) | none |

Dev split: prompt work and threshold tuning only. Test split: reported benchmark and the demo replay (shuffled with a fixed seed, 42).

## Pipeline (per message)

1. **Clean** (plain code): unescape HTML entities (e.g. `&amp;`, `&gt;`), normalise whitespace, strip URLs and `@handles`, drop exact duplicates and retweets, flag near-duplicates for grouping, detect language.
2. **First pass**: model `auto`, low effort, prompt version `cat-v2`. The model predicts the HumAID category (one of the 11 labels) using the official HumAID category definitions (Alam et al., ICWSM 2021) plus a requests-vs-rescue rule (see below). Few-shot set: one example per category with usable train rows (Kerala 2018 train; `missing_or_found_people` from the Maryland floods 2018 train split; `dont_know_cant_judge` has no usable train rows and is defined in the prompt only), plus three extra `requests_or_urgent_needs` examples from the Kerala train split that look like a supply drive, a collection point and a volunteer call. The system prompt and all few-shot turns are sent first and byte-identical on every call, before the post, so the provider can cache the prefix; cached-token counts are recorded whenever the API returns them (Fireworks `usage.cached_tokens`, Anthropic `cache_read_input_tokens` / `cache_creation_input_tokens`). It returns the schema below. Category to lane and priority is mapped in code with `LABEL_MAP` in `signalfire/data.py`; the model never outputs a lane or priority.
3. **Safety net** (plain code): keyword and regex triggers on the cleaned text — `stranded`, `trapped`, `marooned`, `rescue`, `SOS`, urgent-need phrases such as `need boat`, `need food`, `need water`, `need medicine`, `urgent`, `emergency`, `please help`, `missing`, and phone numbers. Any match forces escalation, whatever the first pass said. Recall first: a false trigger costs one extra call; a missed P1 costs a person help.
4. **Escalate** if any of: the safety net fired, `confidence < THRESHOLD` (default 0.8, tuned on dev), `priority == "P1"`, `possibly_urgent == true` while priority is not P1, or the category is `dont_know_cant_judge` (excluded, so not scored as P1). Second call: model `auto`, high effort, same schema and same cached prefix, the first-pass answer appended after the post for context.
5. **Claude reviewer** (optional third stage): only when the safety net fired or `possibly_urgent == true` on the final result and the final category is not P1. Calls Claude Sonnet 5.5 directly through the Anthropic API (`ANTHROPIC_API_KEY`, client pinned to `https://api.anthropic.com` so an ambient `ANTHROPIC_BASE_URL` cannot redirect it) with the same system prompt and few-shot examples (cache breakpoints on the system prompt and the last few-shot example). Claude's answer is final for those messages. Recorded like every other call: arm A, the response `model` name, tokens, cached tokens and latency. If no Anthropic key is configured the stage is skipped and the pipeline answer stands.
6. **Route**: configurable rule. Rule (a): final P1, an excluded category, or `confidence < THRESHOLD` goes to the board. Rule (b): rule (a) or the safety net fired. Everything else is stored and searchable. Dev evaluation scores both rules.
7. **Fail-safe**: if any model call for a message fails after retries (HTTP error, timeout or invalid JSON), the exception is not raised. The message is routed to the board with lane `needs_human_check`, reason `model error`, and the error is recorded on the outcome (`model_error`). These messages count in every metric (they stay in board load, P1 denominators and a `model-error` count). If the first pass fails, no later stage is attempted.
8. Record for every call: response `model` field, latency (ms), input tokens (full-price), cached tokens read, cache-write tokens, output tokens, effort level, arm.

Verify in the Nexus docs how effort is passed to `auto` through the API. If it can't be, use a stricter "reason carefully" instruction for the escalation call and note it in the README.

## Model output schema (JSON only, no prose)

```json
{
  "category": "one of the 11 HumAID labels",
  "confidence": 0.0,
  "possibly_urgent": false,
  "need": "string or null",
  "place": "string or null",
  "people_count": "integer or null",
  "contact": "string or null",
  "reason": "one short sentence"
}
```

`lane` and `priority` are derived from `category` in code via `LABEL_MAP`. `confidence` is the model's probability that the category is right. `possibly_urgent` means the post could plausibly be P1.

## System prompt (first pass and escalation)

The system prompt in `signalfire/classify.py` gives the model the official HumAID category definitions (Alam et al., ICWSM 2021):

- requests_or_urgent_needs: reports of urgent needs or supplies such as food, water, clothing, money, medical supplies or blood
- missing_or_found_people: reports of missing or found people due to the disaster event
- injured_or_dead_people: reports of injured or dead people due to the disaster
- displaced_people_and_evacuations: people who have relocated due to the crisis, even for a short time (includes evacuations)
- infrastructure_and_utility_damage: reports of any type of damage to infrastructure such as buildings, houses, roads, bridges, power lines, communication poles, or vehicles
- rescue_volunteering_or_donation_effort: reports of any type of rescue, volunteering, or donation efforts such as people being transported to safe places, evacuated, receiving medical aid or food, in shelter facilities, or donations of money or services
- caution_and_advice: reports of warnings issued or lifted, guidance and tips related to the disaster
- other_relevant_information: does not belong to the above but still contains important information useful for humanitarian aid
- sympathy_and_support: prayers, thoughts, and emotional support
- not_humanitarian: does not convey humanitarian aid-related information
- dont_know_cant_judge: irrelevant or cannot be judged due to non-English content

It adds the requests-vs-rescue rule (cat-v2): a post that asks for, or announces a need for, supplies, volunteers, donations, doctors or shelter capacity, or gives a contact for such a need, is `requests_or_urgent_needs`, even if it mentions donations, collection points or volunteering; a post reporting help already given, rescues done or money donated is `rescue_volunteering_or_donation_effort`; a news report that people were injured or died is `injured_or_dead_people`. It also says: recall matters most, P1 categories are requests_or_urgent_needs, missing_or_found_people and injured_or_dead_people, missing a real P1 is the worst mistake, set `possibly_urgent` to true if the post could plausibly be one of them, extract need, place, people_count and contact only if stated, and reply with JSON only. Few-shot examples (one per category plus three extra `requests_or_urgent_needs` examples, train split only; the `missing_or_found_people` example comes from the Maryland floods 2018 train split because Kerala has none) are sent as user/assistant turns before the post, identical on every call for prompt caching.

## Server

FastAPI (`signalfire/server.py`). `GET /stream?mode=cached|live&rate=20` sends Server-Sent Events:

- `message`: id, cleaned text, timestamp
- `card`: id, text, lane, priority, need, place, people_count, contact, reason, model, escalated, claude_reviewed, model_error, latency_ms, group_id, group_count, and `path` — the full routing path for the detail panel (first pass with model, effort, answer and confidence; safety-net triggers; escalation reasons; second pass; Claude review; final decision; per-call records)
- `counter`: messages_in, msgs_per_sec, p50_flag_ms, p95_flag_ms, cards, board_share, escalation_share, model_split (open / Claude / by model), est_cost_usd — computed over the prefix of messages emitted so far, so the final counter equals the benchmark numbers
- `done`

Cached mode replays `results/replay.jsonl` with no API calls and is the default. `results/replay_public.jsonl` (committed) holds every replay field except the post text (`text`, `display_text`); `scripts/make_replay.py` joins it with the HumAID Kerala 2018 test split downloaded by `scripts/get_data.py`/`scripts/get_data.sh` (public Hugging Face download, no key) to rebuild `results/replay.jsonl` (git-ignored: it contains dataset text), ordered by tweet timestamp, with handles and URLs stripped. `scripts/demo.py`, the server's `load_replay()` and `scripts/make_static.py` rebuild the replay automatically when it is missing; if the HumAID data is missing they print a one-line instruction to run `scripts/get_data.py`. Live mode runs the real locked pipeline on the test split in timestamp order; it needs the API keys and is for local use only.

`GET /api/summary` serves `results/benchmark.json`, `results/summary.md`, `results/config.json`, `results/routing.json`, `results/generalization.json`, `results/speed.json` and the replay-derived `specific_stats`. `GET /api/quiz` serves the "You vs SignalFire" quiz data (20 Kerala test posts: 5 truly urgent + 15 others, fixed seed 42, ordered by id). The server also serves the built frontend from `web/dist` (including `you-vs-signalfire.html` and `try.html`), so one command runs everything: `python scripts/demo.py` (also `make demo`) rebuilds `results/replay.jsonl` if missing (no key needed), builds the frontend if `web/dist` is missing, and starts the server in cached mode on 127.0.0.1:8000; it works on Windows without make (`make web-build` builds only, `make serve` runs uvicorn with reload).

## Board (web/)

- Top bar: "SignalFire · Kerala floods, August 2018 (replay)" (full text in the tooltip), Cached/Live badge (click to switch; in the static build a non-clickable "Static replay" badge with Live mode hidden), speed control (0.5× to Max), Start/Pause (Replay again when done), Human labels, You vs SignalFire and Try a post links, Report card button
- Counters: posts processed, posts per second, cards on the board (for a human to check), share of feed sent to a human (with a faint "full run:" line from benchmark.json), median time to flag (with p95 and a faint "full run:" line), model split (open vs Claude calls), estimated cost so far; with Human labels on, an extra "Truly urgent caught: x / y so far" counter (final 164 / 189)
- Human labels toggle: each card shows its HumAID label in plain language ("urgent request", "injured or dead", "sympathy and support", …); agreement is judged on urgency (P1 vs not P1): teal "urgent ✓" when both the human label and the pipeline are P1 and the categories match, outlined grey ("not urgent") when the human label is not urgent (amber is reserved for the urgent accent), and neutral grey for disagreements between urgent labels (a different P1 category, or a P1 post the pipeline missed)
- Left column: scrolling incoming feed; stored posts faded, boarded posts marked with the urgent accent
- Main area columns: Urgent request (accent colour, wider), Injured or dead, a stacked column with Missing or found above Needs human check (fail-safe model errors), and Low confidence — other (boarded non-P1 posts). Within each lane, "Specific" cards come first (newest first), then a hairline divider "General appeals and reports (n)" — expanded by default and collapsible — with the general cards. Specific = the final extracted place is a named place more specific than the state (not just Kerala / Kerala, India) AND a need, people count or contact is present; 57 of the 164 true P1 posts on the board are specific (shown in the report card with the definition)
- Card: post text (clamped to 4 lines; full text in the detail panel); extracted need, place, people count and contact when present; one-line reason; model badge (teal for open models, violet for Claude, with the model name); tags for "Escalated", "Claude reviewed", "Model error"; time to flag; Confirm / Dismiss buttons (local state). Display only: text is rendered from `display_text` — mojibake fixed with ftfy and unshowable characters dropped by `signalfire/display.py` in `scripts/make_replay.py` — and leftover bare "http"/"https" link fragments are hidden in card and feed text (the pipeline's `clean()` and the replay `text` sent to the model are unchanged)
- Click a card: detail panel with the full routing path (first pass model/effort/answer/confidence, safety-net triggers, escalation reasons, second pass, Claude review, final decision, model-call table) and the post time as date + IST (e.g. "18 Aug 2018, 14:56 IST")
- Report card drawer: full-test headline (including the specific-P1 count and its definition, and the specific-vs-board urgency comparison "Specific cards were truly urgent 57 of 97 times (59%) vs 164 of 353 (46%) across the board" computed by the server from `results/replay.jsonl`), the same-subset table (SignalFire vs Claude vs DeepSeek alone on the same 600 posts; arm B latency reads "batch (not comparable)" with the real-time Claude note below) from `results/benchmark.json`, a compact Cyclone Idai generalization block from `results/generalization.json` with the honest DeepSeek-alone note, an Ultra-fast vs standard speed block from `results/speed.json` (ranges across the three runs and agreement counts), and the models Nexus Auto chose from `results/routing.json` via `/api/summary`, labelled "measured on the HumAID Kerala 2018 test split; costs estimated from Fireworks and Anthropic public list prices."
- Calm, clean, light background, neutral greys, one accent colour (amber) for urgent, 14–16px text, no emoji, no graphic imagery, sized for a 1280×720 recording
- Frontend build: Vite + React + Tailwind v4. `web/scripts/use-wasm-rollup.mjs` swaps rollup for the WASM build when the native binary is blocked by policy.
- End-to-end test: `web/e2e/e2e.mjs` (`cd web && DEMO_URL=<url> npm run e2e`, against the demo server or the live static URL). It drives the board headless at 1280×720: three full replays, counter parity with `results/benchmark.json`, the detail panel for every card kind (with IST timestamp), Confirm/Dismiss, the report drawer (Idai, speed, routing blocks and non-wrapping same-subset headers), hidden http fragments, top-bar links, the You vs SignalFire quiz (20 posts, 60 s timer, results, attribution footer), Try a post (warm-up GET, 400-char limit, privacy/limit notes, live classification on the Vercel URL) and console errors; screenshots go to `web/e2e/shots` (git-ignored).

## Locked configuration (benchmark)

Locked on dev before running the test split, recorded in `results/config.json`: prompt `cat-v2`, threshold `0.6`, routing rule `(a)` (final P1, excluded category, or confidence < threshold), Claude reviewer on (`claude-sonnet-5-5`). The test split is evaluated once with this configuration and is not used for tuning.

## Benchmark

`python bench/run.py --split test --arms A,B,C,D`

- A: the full SignalFire pipeline with the locked configuration (prompt `cat-v2`, threshold 0.6, routing rule (a), Claude reviewer on).
- D: arm A without the Claude reviewer (ablation).
- B: Claude Sonnet 5.5 on every message, same prompt, few-shot examples and schema, via the Anthropic Message Batches API with prompt caching (`cache_control` breakpoints on the system prompt and last few-shot example). An estimated cost is printed first; if it is above $4, B runs on a fixed random sample of 600 test messages (seed 42) and the report says so.
- C: `deepseek-v4p1-flash-1214-ultrafast` pinned through the Fireworks API, one pass (low effort), no escalation. One test call is made first; if it returns 403, arm C is skipped and the reason recorded in `results/benchmark.json`.

Single-pass arms (B, C) are routed with the locked rule (a) at threshold 0.6 so board metrics are comparable. Raw responses are cached in `results/bench_cache.jsonl` (git-ignored) keyed by message, so an interrupted run resumes without repeating API calls; failed calls are cached as errors and re-raised into the fail-safe path.

Metrics per arm: P1 recall with counts, P1 on board with counts, board load, P1 precision, model-error count, median and p95 time to flag (per-message latency; arm B reports batch turnaround, since the Batches API has no per-request latency), estimated cost per 1,000 messages, model split and Claude share. Arm A also reports the Claude reviewer's calls, cost, categories changed and true P1 fixed/lost relative to arm D. Write `results/benchmark.json` (committed) and per-message `results/runs/<arm>.jsonl` (git-ignored: it contains dataset text).

Dev evaluation (`bench/dev_eval.py`): runs the pipeline on the full dev split (814) and caches every raw response (first pass, escalation pass and Claude reviewer pass for every message that could need one) in `results/dev_cache.jsonl`, so thresholds and routing rules can be re-scored with `--no-api` and no new API calls. It reports P1 recall (with counts, and before the reviewer), P1 precision, P1 on board and board load under both routing rules (a) and (b), escalation share, how often the safety net fired, Claude reviewer calls with cost, true P1 fixed by the reviewer and categories changed, model split (including how often Claude served), average input and output tokens per call, cached-token counts, and estimated cost per 1,000 messages (from public list prices in `bench/prices.json`, labeled as estimates; Anthropic cache reads and writes priced separately) for thresholds 0.6, 0.7, 0.8 and 0.9. Dev is for prompt work and threshold tuning only.


## Generalization, speed and routing

- `python bench/generalize.py --event cyclone_idai_2019`: the locked pipeline (arm A) and DeepSeek alone (arm C) on the whole Cyclone Idai test split (779 scored posts, 118 true P1), no tuning, no prompt changes, no new few-shot examples. Raw responses cache in `results/generalization_cache.jsonl` (git-ignored); aggregate metrics go to `results/generalization.json` (committed). Sri Lanka 2017 was checked first and has only 16 P1 in test (< 40), so Cyclone Idai was chosen.
- `python bench/speed.py --seeds 42,7,123`: 100 Kerala test posts per seed, identical first-pass prompt with `deepseek-v4p1-flash-1214-ultrafast` and standard `deepseek-v4p1-flash-1214`; reports median/p95 latency, answer agreement and estimated cost per run plus ranges in `results/speed.json` (committed).
- `python scripts/routing.py`: serving models Nexus Auto picked on arm A (first pass vs escalation) and Claude reviewer calls, from `results/runs/A.jsonl`, written to `results/routing.json` (committed) and shown in the report card.

## You vs SignalFire (static quiz)

`web/you-vs-signalfire.html` (Vite entry `src/you-vs.tsx`): 20 Kerala test posts sampled with fixed seed 42 (5 truly urgent + 15 others, ordered by id) in `signalfire/quiz.py`. The judge marks each urgent / not urgent within 60 seconds; results show their calls beside SignalFire's recorded decisions (route, lane, predicted category, latency) and the human labels, per post and in totals (urgent caught, posts flagged, time). Data comes from `/api/quiz` locally or `data/quiz.json` in the static build. No keys, nothing leaves the page; the page carries the HumAID attribution footer.

## Try a post (serverless function)

`web/try.html` (Vite entry `src/try.tsx`) posts up to 400 characters to `POST /api/try`, served by `serverless/try.js` (deployed as `api/try.js` in the static build). The function runs the locked first pass (prompt cat-v2, low effort) through Fireworks Nexus Auto (`model: auto`), the plain-code safety net and routing rule (a), with the Claude reviewer off and no escalation. Its prompt, few-shot turns, label map, threshold and safety-net regexes come from `serverless/prompt.json`, generated by `scripts/sync_prompt.py` from the Python source (checked by `tests/test_serverless_prompt.py`). A deterministic fallback extracts simple people counts ("6 people", "20 families") when the model leaves `people_count` empty; the benchmarked pipeline is unchanged. `GET /api/try` is a cheap warm-up ping (no model call, no rate-limit use) that the page sends on open; calls over 3 s show "first call includes server start-up". Limits: 10 requests per IP per hour and 500 per day, best effort per warm server instance (a cold start resets the counters), backed by a capped demo key stored only in Vercel environment variables (`FIREWORKS_API_KEY`). Post text is sent to Fireworks for classification and not logged or stored. Unit tests: `node --test serverless/try.test.mjs`.

## Triage CLI

`python -m signalfire.triage path/to/messages.csv [--out out.csv] [--text-col name]`: reads a CSV with a column of post text (auto-detected among `text`, `tweet_text`, `message`, `content`, `body`), optional `id`/`timestamp` columns, runs the locked pipeline (config from `results/config.json`; Claude reviewer on when `ANTHROPIC_API_KEY` is set) and writes a triaged CSV. Output keeps the original columns (including raw text) and adds `clean_text`, `lane`, `priority`, `need`, `place`, `people`, `contact`, `reason`, `model`, `route`, `model_error`, `latency_ms`; one summary line is printed. Exit codes: 0 success, 2 missing `FIREWORKS_API_KEY` or bad input (friendly message), 3 one or more rows had a model error (brief reason in `model_error`, loud warning). Sample CSV: `examples/sample_messages_invented.csv` (10 invented messages, clearly marked, not from HumAID).

## Static build and deployment

`vite build --mode static` builds three entries (`index.html`, `you-vs-signalfire.html`, `try.html`) into `web/static-dist/` (git-ignored) with relative asset paths. `scripts/make_static.py` records exactly what the cached `/stream` sends into `data/events.json` (so on-screen counters match `results/benchmark.json`), writes the summary JSON files (`benchmark.json`, `config.json`, `routing.json`, `generalization.json`, `speed.json`, `specific_stats.json`, `quiz.json`, `summary.md`) and copies `serverless/try.js` + `prompt.json` into `api/`. `scripts/deploy_static.py` builds and deploys the folder to Vercel with the Vercel CLI (project `signalfire-demo`, alias `https://signalfire-triage.vercel.app`). The static board hides Live mode, shows a "Static replay" badge and the HumAID attribution footer. See DEPLOY.md.

## CI and verification

`.github/workflows/ci.yml` runs pytest (tests needing the dataset/replay files are skipped on a fresh clone/CI) and the frontend build plus `node --test serverless/try.test.mjs` on every push. `scripts/check_judge.py` runs pytest and checks every headline number in README against `results/`, and runs `scripts/recompute.py`. `scripts/recompute.py` rebuilds every Kerala headline number from `results/replay_public.jsonl` plus the HumAID labels and prints a match/mismatch table against `results/benchmark.json`. Dev-split metrics are committed in `results/dev_eval_summary.json` (metrics only, no post text); the locked configuration is in `results/config.json`.

## Repo layout

```
signalfire/  data.py classify.py pipeline.py group.py server.py display.py quiz.py triage.py
bench/       run.py dev_eval.py generalize.py speed.py prices.json
web/         Vite + React + TypeScript + Tailwind; entries index.html, you-vs-signalfire.html, try.html
             src/ App.tsx you-vs.tsx try.tsx env.ts types.ts format.ts components/ e2e/e2e.mjs scripts/record-gif.mjs
serverless/  try.js, try.test.mjs, prompt.json (generated by scripts/sync_prompt.py)
scripts/     get_data.py get_data.sh make_replay.py make_static.py deploy_static.py sync_prompt.py
             routing.py recompute.py check_judge.py demo.py smoke_classify.py
results/     benchmark.json config.json summary.md routing.json generalization.json speed.json
             dev_eval_summary.json replay_public.jsonl; replay.jsonl, runs/, bench_cache.jsonl (git-ignored)
examples/    sample_messages_invented.csv
docs/        demo.gif
tests/       test_classify.py test_pipeline.py test_server.py test_static.py test_triage.py
             test_replay_public.py test_serverless_prompt.py
data/        (git-ignored)
.github/workflows/ci.yml  SPEC.md README.md JUDGE.md DEPLOY.md LICENSE Makefile .env.example
```

## Out of scope

Maps, real social media APIs, automated dispatch, user accounts.
