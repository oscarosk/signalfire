# Deploying SignalFire

The live demo is a keyless static site on Vercel with one serverless function for "Try a post":

- Board: <https://signalfire-triage.vercel.app>
- You vs SignalFire: <https://signalfire-triage.vercel.app/you-vs-signalfire.html>
- Try a post: <https://signalfire-triage.vercel.app/try.html> (`POST /api/try`)

Vercel project: `signalfire-demo` (scope `oscark-coders-projects`), production alias `signalfire-triage.vercel.app` (added as a project domain so it follows production deployments).

## What gets deployed

`scripts/make_static.py` builds the static folder `web/static-dist/` (git-ignored):

- `index.html`, `you-vs-signalfire.html`, `try.html` and `assets/` from `vite build --mode static` (relative asset paths).
- `data/events.json`: exactly what the cached `/stream` sends (messages, cards, counters, done), recorded from `results/replay.jsonl`.
- `data/benchmark.json`, `config.json`, `routing.json`, `generalization.json`, `speed.json`, `specific_stats.json`, `quiz.json`, `summary.md`.
- `api/try.js` (copy of `serverless/try.js`) and `api/prompt.json` (generated from the Python prompt/safety-net/labels by `scripts/sync_prompt.py`).

It needs `results/replay.jsonl`; if missing, `make_static.py` rebuilds it from `results/replay_public.jsonl` plus the HumAID test split (`python scripts/get_data.py`, no key).

## Deploy

```bash
# one-time: Vercel CLI + login
npm install -g vercel
vercel login

# set the Fireworks key for the serverless function (Vercel dashboard: Project
# signalfire-demo -> Settings -> Environment Variables -> Production, or:)
vercel env add FIREWORKS_API_KEY production --project signalfire-demo --sensitive

# build + deploy
python scripts/deploy_static.py
```

`deploy_static.py` runs `make_static.py`, checks the Vercel login, deploys `web/static-dist/` with `vercel deploy --project signalfire-demo --prod --yes`, and prints the deployment URL and the short alias.

Environment changes apply to new deployments, so redeploy after adding or changing `FIREWORKS_API_KEY`. The function reads the key only from `process.env.FIREWORKS_API_KEY`; it is never sent to the browser. Use a capped demo key: the function's limits (10 requests per IP per hour, 500 per day) are best effort in memory per warm instance and a cold start resets them.

## Verify the deployment

```bash
cd web && DEMO_URL="https://signalfire-triage.vercel.app" npm run e2e
```

The e2e test drives the deployed board, report card, quiz and one live Try a post call (it skips the Try call on local servers, which have no `/api/try`). For a local keyless run use `python scripts/get_data.py` then `python scripts/demo.py` (see README).

## Protection notes

- Vercel Authentication is off for this project so the demo is public.
- No Protection Bypass for Automation secret should exist on the project. If one was created (for example by `vercel curl`), revoke it with `vercel project protection disable signalfire-demo --protection-bypass --protection-bypass-secret <secret>`.
