import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { boardHref, quizHref } from "./env";
import { fmtMs, modelLabel } from "./format";

const MAX_CHARS = 400;

const LANE_TITLE: Record<string, string> = {
  urgent_request: "Urgent request",
  injured: "Injured or dead",
  missing_found: "Missing or found",
  needs_human_check: "Needs human check",
  other_p2: "Other P2",
  background: "Background",
  excluded: "Excluded",
};

interface TryResult {
  lane: string;
  priority: string | null;
  category: string;
  confidence: number;
  possibly_urgent: boolean;
  need: string | null;
  place: string | null;
  people_count: number | null;
  contact: string | null;
  reason: string;
  model: string;
  latency_ms: number;
  route: string;
  on_board: boolean;
  safety_net_triggers: string[];
  escalated: boolean;
  claude_reviewed: boolean;
  threshold: number;
}

function TryPage() {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TryResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Warm up the serverless function when the page opens (GET ping, no model
  // call, no rate-limit use) so the first classification is not a cold start.
  useEffect(() => {
    fetch("/api/try", { method: "GET", cache: "no-store" }).catch(() => {});
  }, []);

  const submit = async () => {
    const trimmed = text.trim();
    if (!trimmed) {
      setError("Please enter a post.");
      return;
    }
    if (trimmed.length > MAX_CHARS) {
      setError(`Posts are limited to ${MAX_CHARS} characters.`);
      return;
    }
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await fetch("/api/try", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: trimmed }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(body.error || `Request failed (${res.status}).`);
      } else {
        setResult(body as TryResult);
      }
    } catch {
      setError("Could not reach the classifier. Please try again shortly.");
    } finally {
      setBusy(false);
    }
  };

  const fields: { label: string; value: string }[] = [];
  if (result) {
    if (result.need) fields.push({ label: "Need", value: result.need });
    if (result.place) fields.push({ label: "Place", value: result.place });
    if (result.people_count != null) fields.push({ label: "People", value: String(result.people_count) });
    if (result.contact) fields.push({ label: "Contact", value: result.contact });
  }

  return (
    <div className="min-h-screen bg-stone-100 text-stone-800">
      <header className="flex items-center justify-between border-b border-stone-200 bg-white px-4 py-2">
        <h1 className="text-[15px] text-stone-900">
          <span className="font-semibold">SignalFire</span>
          <span className="text-stone-500"> · Try a post</span>
        </h1>
        <nav className="flex items-center gap-2 text-[13px]">
          <a href={boardHref} className="rounded border border-stone-300 bg-white px-3 py-1 text-stone-700 hover:bg-stone-100">
            Board
          </a>
          <a href={quizHref} className="rounded border border-stone-300 bg-white px-3 py-1 text-stone-700 hover:bg-stone-100">
            You vs SignalFire
          </a>
        </nav>
      </header>

      <main className="mx-auto max-w-3xl space-y-4 px-4 py-5 text-[14px]">
        <section className="rounded-lg border border-stone-200 bg-white p-4">
          <h2 className="mb-2 text-[16px] font-semibold text-stone-900">Classify a post with the locked first pass</h2>
          <p className="mb-3 text-[13px] leading-snug text-stone-600">
            Runs the locked first pass (prompt cat-v2, low effort) through Fireworks Nexus Auto, the plain-code safety
            net and routing rule (a), with the Claude reviewer off.
          </p>
          <textarea
            data-try-input
            value={text}
            maxLength={MAX_CHARS}
            onChange={(e) => setText(e.target.value)}
            rows={4}
            placeholder="Paste a short post, e.g. Need drinking water and boats for 12 people stranded in Aluva."
            className="w-full rounded border border-stone-300 bg-white p-2 text-[14px] text-stone-800 focus:border-stone-500 focus:outline-none"
          />
          <div className="mt-2 flex items-center justify-between">
            <span data-try-count className="text-[12px] text-stone-500">
              {text.length} / {MAX_CHARS} characters
            </span>
            <button
              data-try-submit
              onClick={submit}
              disabled={busy || !text.trim()}
              className="rounded border border-stone-800 bg-stone-800 px-4 py-1.5 font-medium text-white hover:bg-stone-700 disabled:cursor-not-allowed disabled:border-stone-300 disabled:bg-stone-200 disabled:text-stone-500"
            >
              {busy ? "Classifying…" : "Classify"}
            </button>
          </div>
          <p data-try-note className="mt-2 text-[12px] text-stone-500">
            Your text is sent to Fireworks for classification and not stored.
          </p>
          <p data-try-limits className="mt-1 text-[12px] text-stone-400">
            Demo limit: 10 tries per IP per hour and 500 classifications per day, best effort per server instance (a
            cold start resets the counters); the demo runs on a capped demo key.
          </p>
        </section>

        {error && (
          <section
            data-try-error
            className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-[14px] text-amber-900"
          >
            {error}
          </section>
        )}

        {result && (
          <section data-try-result className="space-y-3 rounded-lg border border-stone-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span
                data-try-lane
                className={[
                  "rounded border px-2 py-0.5 text-[14px] font-semibold",
                  result.lane === "urgent_request"
                    ? "border-amber-300 bg-amber-50 text-amber-900"
                    : "border-stone-300 bg-stone-50 text-stone-800",
                ].join(" ")}
              >
                {LANE_TITLE[result.lane] ?? result.lane}
              </span>
              <span data-try-priority className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 text-[13px] text-stone-700">
                {result.priority ?? "excluded from scoring"}
              </span>
              <span className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 text-[13px] text-stone-700">
                {result.category} · confidence {result.confidence.toFixed(2)}
              </span>
              <span className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 text-[13px] text-stone-700">
                {result.on_board ? "Board (human review)" : "Stored"}
              </span>
            </div>

            {fields.length > 0 && (
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[13px]">
                {fields.map((f) => (
                  <div key={f.label} className="contents">
                    <dt className="text-stone-500">{f.label}</dt>
                    <dd className="break-words text-stone-800">{f.value}</dd>
                  </div>
                ))}
              </dl>
            )}

            <p data-try-reason className="text-[14px] leading-snug text-stone-700">
              {result.reason}
            </p>

            {result.safety_net_triggers.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-stone-600">
                <span className="text-stone-500">Safety net:</span>
                {result.safety_net_triggers.map((t) => (
                  <span key={t} className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-amber-900">
                    {t}
                  </span>
                ))}
              </div>
            )}

            <div className="flex flex-wrap gap-2 text-[12px] text-stone-600">
              <span data-try-model className="rounded border border-teal-200 bg-teal-50 px-1.5 py-0.5 font-medium text-teal-800">
                {modelLabel(result.model)} ({result.model})
              </span>
              <span data-try-latency className="rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5">
                {fmtMs(result.latency_ms)}
              </span>
              {result.latency_ms > 3000 && (
                <span data-try-cold className="rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5 text-stone-500">
                  first call includes server start-up
                </span>
              )}
              <span className="rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5">
                possibly urgent: {String(result.possibly_urgent)}
              </span>
            </div>
          </section>
        )}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TryPage />
  </StrictMode>,
);
