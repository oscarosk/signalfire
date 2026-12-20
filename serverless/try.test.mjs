// Unit tests for the "Try a post" serverless function (serverless/try.js).
// Run with: node --test serverless/try.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const handler = require("./try.js");
const T = handler.__test;
const PROMPT = require("./prompt.json");

const REPLY = {
  category: "requests_or_urgent_needs",
  confidence: 0.92,
  possibly_urgent: true,
  need: "drinking water and boats",
  place: "Rasuwa",
  people_count: 12,
  contact: "9847556550",
  reason: "People stranded and asking for water and boats.",
};

function mockRes() {
  return {
    statusCode: 0,
    body: null,
    status(code) {
      this.statusCode = code;
      return this;
    },
    json(payload) {
      this.body = payload;
      return this;
    },
  };
}

function mockFetch(reply = REPLY, model = "accounts/fireworks/models/deepseek-v4p1-flash-1214-ultrafast") {
  const calls = [];
  const impl = async (url, init) => {
    calls.push({ url, init, payload: JSON.parse(init.body) });
    return {
      ok: true,
      status: 200,
      json: async () => ({
        model,
        choices: [{ message: { role: "assistant", content: JSON.stringify(reply) } }],
        usage: { prompt_tokens: 3000, completion_tokens: 90 },
      }),
    };
  };
  return { impl, calls };
}

test("clean strips URLs, handles and HTML entities like the Python pipeline", () => {
  assert.equal(
    T.clean("RT @user: People &amp; kids stranded https://t.co/abc @CMO  please help &gt; now"),
    "RT : People & kids stranded please help > now",
  );
});

test("safety net triggers match the Python patterns", () => {
  assert.ok(T.safetyNetTriggers("family stranded on roof").includes("stranded_or_trapped"));
  assert.ok(T.safetyNetTriggers("please rescue us").includes("rescue"));
  assert.ok(T.safetyNetTriggers("#KeralaSOS").includes("sos"));
  assert.ok(T.safetyNetTriggers("we need boat here").includes("urgent_need"));
  assert.ok(T.safetyNetTriggers("call 9847556550").includes("phone_number"));
  assert.deepEqual(T.safetyNetTriggers("UAE gives Rs 700 crores for flood relief"), []);
});

test("routing rule (a) uses the locked threshold", () => {
  assert.equal(T.route("P1", 0.99), "board");
  assert.equal(T.route("P2", 0.5), "board");
  assert.equal(T.route(null, 0.99), "board");
  assert.equal(T.route("P3", 0.95), "store");
  assert.equal(PROMPT.threshold, 0.6);
});

test("payload is the locked cat-v2 first pass through Auto at low effort", () => {
  const payload = T.buildPayload("Need water in Rasuwa");
  assert.equal(payload.model, "auto");
  assert.equal(payload.reasoning_effort, "low");
  assert.equal(payload.temperature, 0);
  assert.equal(payload.messages.length, PROMPT.prefix_messages.length + 1);
  assert.deepEqual(payload.messages.slice(0, -1), PROMPT.prefix_messages);
  assert.equal(payload.messages[0].role, "system");
  assert.ok(payload.messages.at(-1).content.startsWith("Post:\nNeed water in Rasuwa"));
  assert.ok(payload.messages.at(-1).content.includes("Reply with JSON matching this schema:"));
});

test("handler classifies a post and returns lane, fields, reason, model and latency", async () => {
  T.resetLimits();
  process.env.FIREWORKS_API_KEY = "test-key";
  const { impl, calls } = mockFetch();
  const realFetch = globalThis.fetch;
  globalThis.fetch = impl;
  try {
    const res = mockRes();
    await handler(
      {
        method: "POST",
        headers: { "x-forwarded-for": "10.0.0.1" },
        body: { text: "Need drinking water and boats for 12 people stranded in Rasuwa, call 9847556550" },
      },
      res,
    );
    assert.equal(res.statusCode, 200);
    assert.equal(res.body.lane, "urgent_request");
    assert.equal(res.body.priority, "P1");
    assert.equal(res.body.category, "requests_or_urgent_needs");
    assert.equal(res.body.need, "drinking water and boats");
    assert.equal(res.body.place, "Rasuwa");
    assert.equal(res.body.people_count, 12);
    assert.equal(res.body.contact, "9847556550");
    assert.equal(res.body.reason, REPLY.reason);
    assert.equal(res.body.model, "deepseek-v4p1-flash-1214-ultrafast");
    assert.equal(typeof res.body.latency_ms, "number");
    assert.equal(res.body.route, "board");
    assert.equal(res.body.claude_reviewed, false);
    assert.ok(res.body.safety_net_triggers.includes("phone_number"));
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "https://api.fireworks.ai/inference/v1/chat/completions");
    assert.equal(calls[0].init.headers.Authorization, "Bearer test-key");
    assert.equal(calls[0].payload.model, "auto");
    assert.equal(calls[0].payload.reasoning_effort, "low");
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("handler rejects empty text and text over 400 characters", async () => {
  T.resetLimits();
  const empty = mockRes();
  await handler({ method: "POST", headers: {}, body: { text: "   " } }, empty);
  assert.equal(empty.statusCode, 400);
  const long = mockRes();
  await handler({ method: "POST", headers: {}, body: { text: "x".repeat(401) } }, long);
  assert.equal(long.statusCode, 400);
  assert.match(long.body.error, /400 characters/);
});

test("rate limit: 10 requests per IP per hour, then a friendly 429", async () => {
  T.resetLimits();
  const now = Date.now();
  for (let i = 0; i < T.PER_IP_PER_HOUR; i++) {
    assert.equal(T.consume("10.0.0.2", now + i).ok, true);
  }
  const blocked = T.consume("10.0.0.2", now + 100);
  assert.equal(blocked.ok, false);
  assert.match(blocked.error, /10 tries per hour/);
  // another IP is unaffected
  assert.equal(T.consume("10.0.0.3", now + 100).ok, true);
  // after the hour window it is allowed again
  assert.equal(T.consume("10.0.0.2", now + 60 * 60 * 1000 + 1).ok, true);
});

test("global daily cap: 500 calls per day, then a friendly 429", async () => {
  T.resetLimits();
  const now = Date.now();
  for (let i = 0; i < T.DAILY_CAP; i++) {
    assert.equal(T.consume(`10.1.${Math.floor(i / 250)}.${i % 250}`, now).ok, true);
  }
  const blocked = T.consume("10.9.9.9", now);
  assert.equal(blocked.ok, false);
  assert.match(blocked.error, /daily limit of 500/);
  // next day resets
  assert.equal(T.consume("10.9.9.9", now + 24 * 60 * 60 * 1000).ok, true);
});

test("post text is never logged", async () => {
  T.resetLimits();
  process.env.FIREWORKS_API_KEY = "test-key";
  const secret = "CONFIDENTIAL-POST-TEXT-987654";
  const { impl } = mockFetch();
  const realFetch = globalThis.fetch;
  globalThis.fetch = impl;
  const captured = [];
  const originals = {};
  for (const key of ["log", "info", "warn", "error"]) {
    originals[key] = console[key];
    console[key] = (...args) => captured.push(args.map(String).join(" "));
  }
  try {
    const res = mockRes();
    await handler({ method: "POST", headers: { "x-forwarded-for": "10.0.0.9" }, body: { text: secret } }, res);
    assert.equal(res.statusCode, 200);
  } finally {
    globalThis.fetch = realFetch;
    for (const key of Object.keys(originals)) console[key] = originals[key];
  }
  assert.equal(captured.join("\n").includes(secret), false);
});

test("GET is a cheap warm-up ping: no model call, no rate-limit use", async () => {
  T.resetLimits();
  const realFetch = globalThis.fetch;
  let called = 0;
  globalThis.fetch = async () => {
    called += 1;
    throw new Error("should not be called");
  };
  try {
    const res = mockRes();
    await handler({ method: "GET", headers: { "x-forwarded-for": "10.0.0.50" } }, res);
    assert.equal(res.statusCode, 200);
    assert.deepEqual(res.body, { ok: true, warm: true });
    assert.equal(called, 0);
    // the warm-up did not consume the IP's quota
    for (let i = 0; i < T.PER_IP_PER_HOUR; i++) {
      assert.equal(T.consume("10.0.0.50").ok, true);
    }
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("people counts like '6 people' and '20 families' are extracted when the model leaves them empty", async () => {
  assert.equal(T.extractPeopleCount("6 people are stuck on the roof"), 6);
  assert.equal(T.extractPeopleCount("20 families trapped near Dhunche"), 20);
  assert.equal(T.extractPeopleCount("Need clean drinking water for 1,200 residents"), 1200);
  assert.equal(T.extractPeopleCount("no numbers here at all"), null);

  T.resetLimits();
  process.env.FIREWORKS_API_KEY = "test-key";
  const noCount = { ...REPLY, people_count: null };
  const { impl } = mockFetch(noCount);
  const realFetch = globalThis.fetch;
  globalThis.fetch = impl;
  try {
    const res = mockRes();
    await handler(
      {
        method: "POST",
        headers: { "x-forwarded-for": "10.0.0.51" },
        body: { text: "Need clean drinking water for 20 families trapped near Dhunche, call 9847556550" },
      },
      res,
    );
    assert.equal(res.statusCode, 200);
    assert.equal(res.body.people_count, 20);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("a people count from the model is never overridden by the fallback", async () => {
  T.resetLimits();
  process.env.FIREWORKS_API_KEY = "test-key";
  const { impl } = mockFetch({ ...REPLY, people_count: 12 });
  const realFetch = globalThis.fetch;
  globalThis.fetch = impl;
  try {
    const res = mockRes();
    await handler(
      {
        method: "POST",
        headers: { "x-forwarded-for": "10.0.0.52" },
        body: { text: "6 people and 20 families need water" },
      },
      res,
    );
    assert.equal(res.statusCode, 200);
    assert.equal(res.body.people_count, 12);
  } finally {
    globalThis.fetch = realFetch;
  }
});
