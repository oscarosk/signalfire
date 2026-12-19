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
2. **First pass**: model `auto`, low effort. Returns the schema below.
3. **Escalate** if any of: `confidence < THRESHOLD` (default 0.8, tuned on dev), `priority == "P1"`, `possibly_urgent == true` while priority is not P1. Second call: model `auto`, high effort, same schema, the first-pass answer included for context.
4. **Route**: final P1, or still `confidence < THRESHOLD` after escalation, goes to the board. Everything else is stored and searchable.
5. Record for every call: response `model` field, latency (ms), input tokens, output tokens, effort level, arm.

Verify in the Nexus docs how effort is passed to `auto` through the API. If it can't be, use a stricter "reason carefully" instruction for the escalation call and note it in the README.

## Model output schema (JSON only, no prose)

```json
{
  "lane": "urgent_request | missing_found | injured | other_p2 | background",
  "priority": "P1 | P2 | P3",
  "confidence": 0.0,
  "possibly_urgent": false,
  "need": "string or null",
  "place": "string or null",
  "people_count": "integer or null",
  "contact": "string or null",
  "reason": "one short sentence"
}
```

## System prompt (first pass and escalation)

> You triage social media posts written during a disaster for relief coordinators. Classify one post. P1 means a person needs help now (a request for rescue, food, water, medicine or shelter; a missing or found person; someone injured or dead). P2 means useful situational information (damage, displacement, volunteering or donations). P3 means everything else (advice, sympathy, news, unrelated). Missing a real P1 is the worst mistake: if a post could plausibly be P1, set possibly_urgent to true. Extract need, place, people_count and contact only if the post states them; never guess. Reply with JSON matching the schema and nothing else.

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
