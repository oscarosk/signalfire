import type { CardEvent, PathStep, TriageAnswer } from "../types";
import { displayText, fieldsOf, fmtMs, fmtDateTimeIST, isClaude, modelLabel } from "../format";

interface Props {
  card: CardEvent | null;
  onClose: () => void;
}

const CATEGORY_LABEL: Record<string, string> = {
  requests_or_urgent_needs: "requests_or_urgent_needs (P1)",
  injured_or_dead_people: "injured_or_dead_people (P1)",
  missing_or_found_people: "missing_or_found_people (P1)",
  displaced_people_and_evacuations: "displaced_people_and_evacuations (P2)",
  infrastructure_and_utility_damage: "infrastructure_and_utility_damage (P2)",
  rescue_volunteering_or_donation_effort: "rescue_volunteering_or_donation_effort (P2)",
  caution_and_advice: "caution_and_advice (P3)",
  other_relevant_information: "other_relevant_information (P3)",
  sympathy_and_support: "sympathy_and_support (P3)",
  not_humanitarian: "not_humanitarian (P3)",
  dont_know_cant_judge: "dont_know_cant_judge (excluded)",
};

const LANE_LABEL: Record<string, string> = {
  urgent_request: "Urgent request",
  injured: "Injured or dead",
  missing_found: "Missing or found",
  needs_human_check: "Needs human check",
  other_p2: "Other P2",
  background: "Background",
  excluded: "Excluded",
};

function StepTitle({ n, title, right }: { n: string; title: string; right?: string }) {
  return (
    <div className="mb-1 flex items-baseline justify-between gap-2">
      <h3 className="text-[13px] font-semibold tracking-wide text-stone-500 uppercase">
        <span className="mr-1.5 inline-block w-4 text-stone-400">{n}</span>
        {title}
      </h3>
      {right && <span className="text-[12px] text-stone-500">{right}</span>}
    </div>
  );
}

function ModelChip({ model }: { model: string }) {
  const claude = isClaude(model);
  return (
    <span
      title={model}
      className={[
        "rounded border px-1.5 py-0.5 text-[12px] font-medium",
        claude
          ? "border-violet-200 bg-violet-50 text-violet-800"
          : "border-teal-200 bg-teal-50 text-teal-800",
      ].join(" ")}
    >
      {modelLabel(model)}
    </span>
  );
}

function Answer({ a }: { a: TriageAnswer }) {
  return (
    <div className="space-y-1 text-[13px] text-stone-700">
      <p>
        <span className="text-stone-500">Category </span>
        <span className="font-medium text-stone-900">{CATEGORY_LABEL[a.category] ?? a.category}</span>
      </p>
      <p className="flex flex-wrap items-center gap-x-3">
        <span>
          <span className="text-stone-500">Confidence </span>
          {a.confidence.toFixed(2)}
        </span>
        <span>
          <span className="text-stone-500">possibly_urgent </span>
          {String(a.possibly_urgent)}
        </span>
      </p>
      {a.reason && <p className="text-stone-600 italic">{a.reason}</p>}
    </div>
  );
}

function PassBlock({ step }: { step: TriageAnswer & { model: string; effort: string; latency_ms: number } }) {
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-stone-600">
        <ModelChip model={step.model} />
        <span className="rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5">effort: {step.effort}</span>
        <span>{fmtMs(step.latency_ms)}</span>
      </div>
      <Answer a={step} />
    </div>
  );
}

export default function DetailPanel({ card, onClose }: Props) {
  if (!card) return null;
  const p: PathStep = card.path;
  const fields = fieldsOf(card);
  return (
    <div className="fixed inset-0 z-40 flex justify-end" onClick={onClose}>
      <div className="absolute inset-0 bg-stone-900/20" />
      <aside
        data-panel="detail"
        className="relative z-10 flex h-full w-[440px] flex-col overflow-y-auto border-l border-stone-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 flex items-center justify-between border-b border-stone-200 bg-white px-4 py-3">
          <div>
            <h2 className="text-[15px] font-semibold text-stone-900">Routing path</h2>
            <p className="text-[12px] text-stone-500">
              {LANE_LABEL[card.lane] ?? card.lane} · {fmtDateTimeIST(card.timestamp)}
            </p>
          </div>
          <button
            onClick={onClose}
            aria-label="Close"
            className="rounded border border-stone-300 px-2 py-0.5 text-[13px] text-stone-600 hover:bg-stone-100"
          >
            Close
          </button>
        </div>

        <div className="space-y-4 px-4 py-4 text-[14px]">
          <p className="text-[15px] leading-snug text-stone-800">{displayText(card.display_text ?? card.text)}</p>

          <section className="rounded-lg border border-stone-200 p-3">
            <StepTitle n="1" title="First pass" />
            {p.first ? (
              <PassBlock step={p.first} />
            ) : (
              <p className="text-[13px] text-stone-600">First pass failed (see model error below).</p>
            )}
          </section>

          <section className="rounded-lg border border-stone-200 p-3">
            <StepTitle n="2" title="Safety net" />
            {p.safety_net_triggers.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {p.safety_net_triggers.map((t) => (
                  <span
                    key={t}
                    className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[12px] text-amber-900"
                  >
                    {t}
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-[13px] text-stone-500">No triggers matched.</p>
            )}
            <p className="mt-2 text-[12px] text-stone-500">
              Escalation reasons:{" "}
              {p.escalate_reasons.length > 0 ? p.escalate_reasons.join(", ") : "none"}
            </p>
          </section>

          <section className="rounded-lg border border-stone-200 p-3">
            <StepTitle n="3" title="Second pass (high effort)" />
            {p.second ? (
              <PassBlock step={p.second} />
            ) : (
              <p className="text-[13px] text-stone-500">
                {p.escalated ? "Second pass did not produce an answer." : "Not escalated — first pass carried forward."}
              </p>
            )}
          </section>

          <section className="rounded-lg border border-stone-200 p-3">
            <StepTitle n="4" title="Claude review" />
            {p.claude_review ? (
              <PassBlock step={p.claude_review} />
            ) : (
              <p className="text-[13px] text-stone-500">
                Not reviewed — the reviewer runs only when the safety net fired or possibly_urgent is true and the
                final category is not P1.
              </p>
            )}
          </section>

          <section className="rounded-lg border border-stone-300 bg-stone-50 p-3">
            <StepTitle n="5" title="Final decision" right={fmtMs(card.latency_ms) + " to flag"} />
            {card.model_error && (
              <p className="mb-2 rounded border border-amber-300 bg-amber-50 px-2 py-1 text-[13px] text-amber-900">
                Model error: {card.model_error}
              </p>
            )}
            <Answer a={p.final} />
            <p className="mt-1.5 text-[13px] text-stone-700">
              <span className="text-stone-500">Lane </span>
              {LANE_LABEL[card.lane] ?? card.lane}
              <span className="mx-2 text-stone-300">·</span>
              <span className="text-stone-500">Route </span>
              {p.route === "board" ? "Board (human review)" : "Stored"}
            </p>
            {fields.length > 0 && (
              <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-[13px]">
                {fields.map((f) => (
                  <div key={f.label} className="contents">
                    <dt className="text-stone-500">{f.label}</dt>
                    <dd className="break-words text-stone-800">{f.value}</dd>
                  </div>
                ))}
              </dl>
            )}
          </section>

          <section className="rounded-lg border border-stone-200 p-3">
            <StepTitle n="6" title="Model calls" />
            <table className="w-full text-left text-[12px] text-stone-700">
              <thead className="text-stone-500">
                <tr>
                  <th className="py-1 pr-2 font-medium">Model</th>
                  <th className="pr-2 font-medium">Effort</th>
                  <th className="pr-2 font-medium">Latency</th>
                  <th className="pr-2 font-medium">In</th>
                  <th className="font-medium">Out</th>
                </tr>
              </thead>
              <tbody>
                {p.records.map((r, i) => (
                  <tr key={i} className="border-t border-stone-100">
                    <td className="py-1 pr-2" title={r.model}>
                      {modelLabel(r.model)}
                    </td>
                    <td className="pr-2">{r.effort}</td>
                    <td className="pr-2">{fmtMs(r.latency_ms)}</td>
                    <td className="pr-2">{r.input_tokens.toLocaleString()}</td>
                    <td>{r.output_tokens.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      </aside>
    </div>
  );
}
