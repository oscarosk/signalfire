// Vercel serverless function for the "Try a post" demo (POST /api/try).
//
// Runs the locked first pass (prompt cat-v2, low effort) through Fireworks
// Nexus Auto (model "auto"), the plain-code safety net and routing rule (a),
// with the Claude reviewer off. The prompt, few-shot examples, label map,
// threshold and safety-net patterns come from ./prompt.json, generated from
// the Python source by scripts/sync_prompt.py so the two cannot drift.
//
// Privacy: the post text is sent to Fireworks for classification and is not
// logged or stored here. The Fireworks key lives only in Vercel environment
// variables (FIREWORKS_API_KEY).
//
// Limits: 10 requests per IP per hour and a global cap of 500 calls per day,
// kept in memory per warm function instance (best effort; a cold start resets
// the counters). Requests over a limit get a friendly 429 message.
"use strict";

const PROMPT = require("./prompt.json");

const FIREWORKS_URL = "https://api.fireworks.ai/inference/v1/chat/completions";
const MAX_CHARS = PROMPT.max_chars;
const PER_IP_PER_HOUR = PROMPT.limits.per_ip_per_hour;
const DAILY_CAP = PROMPT.limits.daily_cap;
const WINDOW_MS = 60 * 60 * 1000;
const TIMEOUT_MS = 30000;

const ipHits = new Map(); // ip -> [timestamps ms]
let daily = { date: "", count: 0 };

function resetLimits() {
  ipHits.clear();
  daily = { date: "", count: 0 };
}

function utcDate(now) {
  return new Date(now).toISOString().slice(0, 10);
}

// Reserve one request for this IP. Returns { ok: true } or { ok: false, error }.
function consume(ip, now = Date.now()) {
  const day = utcDate(now);
  if (daily.date !== day) daily = { date: day, count: 0 };
  const key = ip || "unknown";
  const hits = (ipHits.get(key) || []).filter((t) => now - t < WINDOW_MS);
  if (hits.length >= PER_IP_PER_HOUR) {
    ipHits.set(key, hits);
    return {
      ok: false,
      error: `You've reached the demo limit of ${PER_IP_PER_HOUR} tries per hour. Please come back a little later.`,
    };
  }
  if (daily.count >= DAILY_CAP) {
    ipHits.set(key, hits);
    return {
      ok: false,
      error: `The demo has reached its daily limit of ${DAILY_CAP} classifications. Please try again tomorrow.`,
    };
  }
  hits.push(now);
  ipHits.set(key, hits);
  daily.count += 1;
  return { ok: true };
}

// ------------------------------------------------------------------ text + rules

const NAMED_ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

function unescapeHtml(s) {
  return s.replace(/&(#[xX]?[0-9a-fA-F]+|[a-zA-Z]+);/g, (match, ent) => {
    if (ent[0] === "#") {
      const hex = ent[1] === "x" || ent[1] === "X";
      const code = parseInt(hex ? ent.slice(2) : ent.slice(1), hex ? 16 : 10);
      if (Number.isFinite(code)) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return match;
        }
      }
      return match;
    }
    return Object.prototype.hasOwnProperty.call(NAMED_ENTITIES, ent) ? NAMED_ENTITIES[ent] : match;
  });
}

function clean(text) {
  let s = unescapeHtml(String(text));
  s = s.replace(/https?:\/\/\S+|www\.\S+/gi, " ");
  s = s.replace(/@\w+/g, " ");
  return s.replace(/\s+/g, " ").trim();
}

const SAFETY_NET = PROMPT.safety_net.map((p) => ({
  name: p.name,
  regex: new RegExp(p.source, p.flags),
}));

function safetyNetTriggers(cleanedText) {
  return SAFETY_NET.filter((p) => p.regex.test(cleanedText)).map((p) => p.name);
}

// Locked routing rule (a): board if final P1, excluded category, or confidence
// below the locked threshold.
function route(priority, confidence, threshold = PROMPT.threshold) {
  if (priority === "P1" || priority === null || confidence < threshold) return "board";
  return "store";
}

function userContent(text) {
  return `${PROMPT.user_content_prefix}${text}${PROMPT.user_content_suffix}`;
}

function buildPayload(cleanedText) {
  return {
    model: PROMPT.auto_model,
    messages: [...PROMPT.prefix_messages, { role: "user", content: userContent(cleanedText) }],
    temperature: 0,
    reasoning_effort: PROMPT.effort,
  };
}

function parseResult(content) {
  let text = String(content || "").trim();
  if (text.startsWith("```")) {
    text = text.split("\n").slice(1).join("\n");
    if (text.endsWith("```")) text = text.slice(0, -3);
    text = text.trim();
  }
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start === -1 || end <= start) throw new Error("no JSON object in model reply");
  let obj;
  try {
    obj = JSON.parse(text.slice(start, end + 1));
  } catch {
    throw new Error("invalid triage JSON");
  }
  if (!obj || typeof obj !== "object") throw new Error("invalid triage JSON");
  if (!Object.prototype.hasOwnProperty.call(PROMPT.labels, obj.category)) {
    throw new Error("unknown category");
  }
  const confidence = Number(obj.confidence);
  if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
    throw new Error("invalid confidence");
  }
  const peopleRaw = obj.people_count;
  const people =
    peopleRaw === null || peopleRaw === undefined || peopleRaw === ""
      ? null
      : Number.isFinite(Number(peopleRaw))
        ? Math.trunc(Number(peopleRaw))
        : null;
  const str = (v) => (typeof v === "string" && v.trim() ? v : null);
  return {
    category: obj.category,
    confidence,
    possibly_urgent: Boolean(obj.possibly_urgent),
    need: str(obj.need),
    place: str(obj.place),
    people_count: people,
    contact: str(obj.contact),
    reason: typeof obj.reason === "string" ? obj.reason : "",
  };
}

// Deterministic fallback for simple counts the model left empty
// ("6 people", "20 families", "12 stranded"). Never overrides a model value.
const PEOPLE_RE = /\b(\d[\d,]*)\s+(people|persons?|family|families|kids|children|men|women|residents|villagers|tourists|workers|pilgrims|passengers|injured|dead|missing|stranded)\b/i;

function extractPeopleCount(cleanedText) {
  const match = PEOPLE_RE.exec(String(cleanedText || ""));
  if (!match) return null;
  const value = parseInt(match[1].replace(/,/g, ""), 10);
  return Number.isFinite(value) && value > 0 && value <= 100000 ? value : null;
}

function shortModel(model) {
  const m = String(model || "");
  return m.startsWith("accounts/fireworks/models/") ? m.split("/").pop() : m;
}

async function classifyText(text, { apiKey, fetchImpl = fetch, now = () => Date.now() } = {}) {
  const cleaned = clean(text);
  const triggers = safetyNetTriggers(cleaned);
  const payload = buildPayload(cleaned);
  const started = now();
  let response;
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    response = await fetchImpl(FIREWORKS_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    clearTimeout(timer);
  } catch {
    throw new Error("request failed");
  }
  const latencyMs = now() - started;
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const body = await response.json();
  let content = body?.choices?.[0]?.message?.content;
  if (Array.isArray(content)) {
    content = content.map((b) => (b && typeof b.text === "string" ? b.text : "")).join("");
  }
  if (typeof content !== "string") throw new Error("unexpected response shape");
  const result = parseResult(content);
  if (result.people_count === null) {
    const fallback = extractPeopleCount(cleaned);
    if (fallback !== null) result.people_count = fallback;
  }
  const label = PROMPT.labels[result.category];
  const routeTo = route(label.priority, result.confidence, PROMPT.threshold);
  return {
    lane: label.lane,
    priority: label.priority,
    category: result.category,
    confidence: result.confidence,
    possibly_urgent: result.possibly_urgent,
    need: result.need,
    place: result.place,
    people_count: result.people_count,
    contact: result.contact,
    reason: result.reason,
    model: shortModel(body.model),
    latency_ms: Math.round(latencyMs * 10) / 10,
    route: routeTo,
    on_board: routeTo === "board",
    safety_net_triggers: triggers,
    escalated: false,
    claude_reviewed: false,
    threshold: PROMPT.threshold,
  };
}

// ------------------------------------------------------------------ handler

function clientIp(req) {
  const fwd = req.headers && (req.headers["x-forwarded-for"] || req.headers["X-Forwarded-For"]);
  if (typeof fwd === "string" && fwd.trim()) return fwd.split(",")[0].trim();
  return (req.socket && req.socket.remoteAddress) || "unknown";
}

async function handler(req, res) {
  // Cheap warm-up ping when the page opens: no model call, no rate-limit use.
  if (req.method === "GET" || req.method === "HEAD") {
    res.status(200).json({ ok: true, warm: true });
    return;
  }
  if (req.method !== "POST") {
    res.status(405).json({ error: "Use POST." });
    return;
  }
  let body = req.body;
  if (typeof body === "string") {
    try {
      body = JSON.parse(body);
    } catch {
      body = {};
    }
  }
  const text = body && typeof body.text === "string" ? body.text : "";
  if (!text.trim()) {
    res.status(400).json({ error: "Please enter a post." });
    return;
  }
  if (text.length > MAX_CHARS) {
    res.status(400).json({ error: `Posts are limited to ${MAX_CHARS} characters.` });
    return;
  }
  const limit = consume(clientIp(req));
  if (!limit.ok) {
    res.status(429).json({ error: limit.error });
    return;
  }
  const apiKey = process.env.FIREWORKS_API_KEY;
  if (!apiKey) {
    res.status(503).json({ error: "The classifier is not configured." });
    return;
  }
  try {
    const result = await classifyText(text, { apiKey });
    res.status(200).json(result);
  } catch {
    // Never echo or log the post text.
    res.status(502).json({ error: "The classifier is unavailable right now. Please try again shortly." });
  }
}

module.exports = handler;
module.exports.__test = {
  clean,
  extractPeopleCount,
  safetyNetTriggers,
  route,
  buildPayload,
  parseResult,
  classifyText,
  consume,
  resetLimits,
  MAX_CHARS,
  PER_IP_PER_HOUR,
  DAILY_CAP,
};
