# SignalFire: build spec

SignalFire triages a live stream of disaster messages for relief coordinators. Fast open models read everything; urgent or uncertain messages get a second opinion; a human confirms every card. Built for the Fireworks Ultra-fast Buildathon (Indie track, Nexus Auto open + closed).

## Non-negotiables

- All model calls in the product go to the Fireworks chat completions API with model `auto` (Nexus Auto), except the arm B and arm C baselines in the benchmark.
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
2. **First pass**: model `auto`, low effort. The model predicts the HumAID category (one of the 11 labels) using the official HumAID category definitions (Alam et al., ICWSM 2021), with one or two short few-shot examples per category taken from the train split only. It returns the schema below. Category to lane and priority is mapped in code with `LABEL_MAP` in `signalfire/data.py`; the model never outputs a lane or priority.
3. **Safety net** (plain code): keyword and regex triggers on the cleaned text — `stranded`, `trapped`, `marooned`, `rescue`, `SOS`, urgent-need phrases such as `need boat`, `need food`, `need water`, `need medicine`, `urgent`, `emergency`, `please help`, `missing`, and phone numbers. Any match forces escalation, whatever the first pass said. Recall first: a false trigger costs one extra call; a missed P1 costs a person help.
4. **Escalate** if any of: the safety net fired, `confidence < THRESHOLD` (default 0.8, tuned on dev), `priority == "P1"`, `possibly_urgent == true` while priority is not P1, or the category is `dont_know_cant_judge` (excluded, so not scored as P1). Second call: model `auto`, high effort, same schema, the first-pass answer included for context.
5. **Route**: final P1, an excluded category, or still `confidence < THRESHOLD` after escalation, goes to the board. Everything else is stored and searchable.
6. Record for every call: response `model` field, latency (ms), input tokens, output tokens, effort level, arm.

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

It adds: recall matters most, P1 categories are requests_or_urgent_needs, missing_or_found_people and injured_or_dead_people, missing a real P1 is the worst mistake, set `possibly_urgent` to true if the post could plausibly be one of them, extract need, place, people_count and contact only if stated, and reply with JSON only. Few-shot examples (one or two per category, train split only; `missing_or_found_people` examples come from the Maryland floods 2018 train split because Kerala has none) are sent as user/assistant turns before the post.

## Server

FastAPI. `GET /stream?mode=live|cached&rate=20` sends Server-Sent Events:

- `message`: id, cleaned text, timestamp
- `card`: id, text, lane, priority, need, place, people_count, contact, reason, model, escalated, latency_ms, group_id, group_count
- `counter`: messages_in, msgs_per_sec, p50_flag_ms, p95_flag_ms, cards, escalation_share, model_split, est_cost_usd
- `done`

`--record` saves the stream to `results/replay.jsonl`. Cached mode replays it with no API calls and is the deployed default.

## Board (web/)

- Top: live counters
- Left: scrolling feed
- Right: four lanes (Urgent request, Missing or found, Injured, Other P2), cards newest first, P1 lanes on top
- Card: text, extracted fields, reason, model badge (one colour for open models, one for Claude), escalated tag, group count, Confirm, Dismiss, Duplicate-of buttons
- Report card panel: reads `results/benchmark.json`, shows arms A to C side by side
- Live or Cached toggle
- Calm, clean, light background, no emoji, no graphic imagery

## Benchmark

`python bench/run.py --split test --arms A,B,C[,D]`

- A: SignalFire pipeline on `auto`
- B: every message to one Claude model via the Anthropic API, same prompt and schema
- C: every message to one Fireworks open model (the Ultra-fast model), no escalation
- D (optional): arm A without escalation

Metrics: P1 recall (headline), P1 precision, board load (share of messages shown to a human), macro F1 over the four lanes, p50 and p95 time to flag, throughput at fixed concurrency, estimated cost per 1,000 messages, model split. Write `results/benchmark.json` and per-message `results/runs/<arm>.jsonl`. Resume safely.

Dev evaluation (`bench/dev_eval.py`): runs the pipeline on the full dev split (814) and caches every raw response (first pass and escalation pass) in `results/dev_cache.jsonl`, so thresholds can be re-scored with `--no-api` and no new API calls. It reports P1 recall (with counts), P1 precision, board load, escalation share, how often the safety net fired, model split (including how often Claude served) and estimated cost (from public list prices in `bench/prices.json`, labeled as estimates) for thresholds 0.6, 0.7, 0.8 and 0.9. Dev is for prompt work and threshold tuning only.

## Repo layout

```
signalfire/  data.py classify.py pipeline.py group.py server.py
bench/       run.py dev_eval.py prices.json
web/         Vite + React + TypeScript + Tailwind
scripts/     get_data.sh
results/     benchmark.json replay.jsonl runs/
data/        (git-ignored)
SPEC.md README.md DEPLOY.md Makefile .env.example
```

## Out of scope

Maps, real social media APIs, automated dispatch, user accounts.
