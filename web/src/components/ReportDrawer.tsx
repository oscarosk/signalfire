import type { Summary } from "../types";
import { fmtMs, fmtUsd } from "../format";

interface Props {
  open: boolean;
  summary: Summary | null;
  onClose: () => void;
}

function pct(x: number, digits = 3): string {
  return x.toFixed(digits);
}

export default function ReportDrawer({ open, summary, onClose }: Props) {
  if (!open) return null;
  const bench = summary?.benchmark ?? null;
  if (!bench) {
    return (
      <div className="fixed inset-0 z-40 flex justify-end" onClick={onClose}>
        <div className="absolute inset-0 bg-stone-900/20" />
        <aside
          data-panel="report"
          className="relative z-10 h-full w-[560px] overflow-y-auto border-l border-stone-200 bg-white p-6 shadow-xl"
          onClick={(e) => e.stopPropagation()}
        >
          <p className="text-[14px] text-stone-600">Loading benchmark results…</p>
        </aside>
      </div>
    );
  }
  const a = bench.arms.A;
  const d = bench.arms.D;
  const sub = bench.comparisons.same_subset_600_seed42.arms;
  const rt = bench.comparisons.realtime_claude_50_seed7;
  const labels: Record<string, string> = {
    A: "SignalFire (full pipeline)",
    B: "Claude Sonnet 5.5 only (batch)",
    C: "DeepSeek alone (one pass)",
    D: "SignalFire without reviewer",
  };
  return (
    <div className="fixed inset-0 z-40 flex justify-end" onClick={onClose}>
      <div className="absolute inset-0 bg-stone-900/20" />
      <aside
        data-panel="report"
        className="relative z-10 flex h-full w-[680px] flex-col overflow-y-auto border-l border-stone-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 flex items-center justify-between border-b border-stone-200 bg-white px-5 py-3">
          <h2 className="text-[15px] font-semibold text-stone-900">Report card</h2>
          <button
            onClick={onClose}
            className="rounded border border-stone-300 px-2 py-0.5 text-[13px] text-stone-600 hover:bg-stone-100"
          >
            Close
          </button>
        </div>

        <div className="space-y-5 px-5 py-4 text-[14px] text-stone-800">
          <p className="text-[12px] leading-snug text-stone-500">
            Measured on the HumAID Kerala 2018 test split; costs estimated from Fireworks and Anthropic public list
            prices.
          </p>

          <section>
            <h3 className="mb-1 text-[13px] font-semibold tracking-wide text-stone-500 uppercase">
              Full-test headline — arm A, {bench.n.toLocaleString()} posts ({bench.p1_true} true P1)
            </h3>
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-lg border border-stone-200 bg-stone-50 p-2.5">
                <div className="text-[12px] text-stone-500">P1 recall</div>
                <div className="text-[20px] font-semibold text-stone-900">{pct(a.p1_recall)}</div>
                <div className="text-[12px] text-stone-500">
                  {a.tp}/{a.p1_true}
                </div>
              </div>
              <div className="rounded-lg border border-stone-200 bg-stone-50 p-2.5">
                <div className="text-[12px] text-stone-500">P1 on board</div>
                <div className="text-[20px] font-semibold text-stone-900">{pct(a.p1_on_board_recall)}</div>
                <div className="text-[12px] text-stone-500">
                  {a.p1_on_board}/{a.p1_true}
                </div>
              </div>
              <div className="rounded-lg border border-stone-200 bg-stone-50 p-2.5">
                <div className="text-[12px] text-stone-500">Board load</div>
                <div className="text-[20px] font-semibold text-stone-900">{pct(a.board_load)}</div>
                <div className="text-[12px] text-stone-500">
                  {a.board.toLocaleString()}/{a.n.toLocaleString()} posts
                </div>
              </div>
            </div>
            <p className="mt-2 text-[13px] text-stone-600">
              P1 precision {pct(a.p1_precision)} · est. {fmtUsd(a.est_cost_per_1k_usd)} per 1,000 posts · median{" "}
              {fmtMs(a.time_to_flag_ms_median)}, p95 {fmtMs(a.time_to_flag_ms_p95)} to flag
              {a.reviewer
                ? ` · Claude reviewer: ${a.reviewer.calls} calls, ${fmtUsd(a.reviewer.cost_usd)}, fixed ${a.reviewer.p1_fixed} P1`
                : ""}
              . Without the reviewer (arm D): recall {pct(d.p1_recall)} ({d.tp}/{d.p1_true}), on board{" "}
              {d.p1_on_board}/{d.p1_true}, {fmtUsd(d.est_cost_per_1k_usd)} per 1,000.
            </p>
            {bench.comparisons.arm_a_board_p1_specific && (
              <p data-specific-note className="mt-2 rounded-md border border-stone-200 bg-stone-50 p-2 text-[12px] leading-snug text-stone-600">
                <span className="font-semibold text-stone-800">
                  Specific urgent posts on the board: {bench.comparisons.arm_a_board_p1_specific.count} /{" "}
                  {bench.comparisons.arm_a_board_p1_specific.total}
                </span>{" "}
                true P1 posts are specific. {bench.comparisons.arm_a_board_p1_specific.definition}
              </p>
            )}
            {summary?.specific_stats && (
              <p
                data-specific-compare
                className="mt-2 rounded-md border border-stone-200 bg-stone-50 p-2 text-[12px] leading-snug text-stone-600"
              >
                Specific cards were truly urgent{" "}
                <span className="font-semibold text-stone-800">
                  {summary.specific_stats.specific_urgent} of {summary.specific_stats.specific_total} times (
                  {Math.round(summary.specific_stats.specific_share * 100)}%)
                </span>{" "}
                vs{" "}
                <span className="font-semibold text-stone-800">
                  {summary.specific_stats.board_urgent} of {summary.specific_stats.board_total} (
                  {Math.round(summary.specific_stats.board_share * 100)}%)
                </span>{" "}
                across the board.
              </p>
            )}
          </section>

          <section>
            <h3 className="mb-1 text-[13px] font-semibold tracking-wide text-stone-500 uppercase">
              Same-subset comparison — the same 600 posts (seed 42, {sub.A.p1_true} true P1)
            </h3>
            <table className="w-full text-left text-[13px]">
              <thead className="text-[12px] text-stone-500">
                <tr className="border-b border-stone-200">
                  <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Arm</th>
                  <th className="py-1.5 pr-2 font-medium whitespace-nowrap">P1 recall</th>
                  <th className="py-1.5 pr-2 font-medium whitespace-nowrap">P1 on board</th>
                  <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Load</th>
                  <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Prec.</th>
                  <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Est. $/1k</th>
                  <th className="py-1.5 font-medium whitespace-nowrap">p50</th>
                </tr>
              </thead>
              <tbody>
                {(["A", "B", "C", "D"] as const).map((k) => {
                  const m = sub[k];
                  return (
                    <tr
                      key={k}
                      className={[
                        "border-b border-stone-100",
                        k === "A" ? "bg-stone-50 font-medium" : "",
                      ].join(" ")}
                    >
                      <td className="py-1.5 pr-2">
                        <span className="mr-1.5 text-stone-400">{k}</span>
                        {labels[k]}
                      </td>
                      <td className="py-1.5 pr-2 whitespace-nowrap">
                        {pct(m.p1_recall)} ({m.tp}/{m.p1_true})
                      </td>
                      <td className="py-1.5 pr-2 whitespace-nowrap">
                        {pct(m.p1_on_board_recall)} ({m.p1_on_board}/{m.p1_true})
                      </td>
                      <td className="py-1.5 pr-2 whitespace-nowrap">{pct(m.board_load)}</td>
                      <td className="py-1.5 pr-2 whitespace-nowrap">{pct(m.p1_precision)}</td>
                      <td className="py-1.5 pr-2 whitespace-nowrap">{fmtUsd(m.est_cost_per_1k_usd)}</td>
                      <td className="py-1.5 whitespace-nowrap">
                        {k === "B" ? (
                          <span data-batch-latency className="text-stone-500">
                            batch (not comparable)
                          </span>
                        ) : (
                          fmtMs(m.time_to_flag_ms_median)
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="mt-2 text-[12px] leading-snug text-stone-500">
              Claude-only arm B ran on this 600-post sample through the Message Batches API with prompt caching; its
              latency is batch turnaround (156 s), not per-post latency. Real-time Claude Sonnet 5.5 on 50 of the same
              posts (Messages API, prompt caching, seed 7): median {fmtMs(rt.latency_ms_median)}, p95{" "}
              {fmtMs(rt.latency_ms_p95)}, est. {fmtUsd(rt.est_cost_per_1k_usd)} per 1,000 at standard list prices.
            </p>
          </section>

          {summary?.generalization && (() => {
            const g = summary.generalization!;
            const ga = g.arms.A;
            const gc = g.arms.C;
            const added = a.p1_on_board - d.p1_on_board;
            return (
              <section data-idai-section>
                <h3 className="mb-1 text-[13px] font-semibold tracking-wide text-stone-500 uppercase">
                  Generalization — Cyclone Idai 2019 (untouched test, {g.n} posts, {g.p1_true} true P1)
                </h3>
                <table className="w-full text-left text-[13px]">
                  <thead className="text-[12px] text-stone-500">
                    <tr className="border-b border-stone-200">
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Arm</th>
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">P1 recall</th>
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">P1 on board</th>
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Load</th>
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Est. $/1k</th>
                      <th className="py-1.5 font-medium whitespace-nowrap">p50</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(
                      [
                        ["A", "SignalFire full pipeline (locked)", ga],
                        ["C", "DeepSeek alone, one pass", gc],
                      ] as const
                    ).map(([key, label, m]) => (
                      <tr key={key} className={["border-b border-stone-100", key === "A" ? "bg-stone-50 font-medium" : ""].join(" ")}>
                        <td className="py-1.5 pr-2">
                          <span className="mr-1.5 text-stone-400">{key}</span>
                          {label}
                        </td>
                        <td className="py-1.5 pr-2 whitespace-nowrap">
                          {pct(m.p1_recall)} ({m.tp}/{m.p1_true})
                        </td>
                        <td className="py-1.5 pr-2 whitespace-nowrap">
                          {pct(m.p1_on_board_recall)} ({m.p1_on_board}/{m.p1_true})
                        </td>
                        <td className="py-1.5 pr-2 whitespace-nowrap">{pct(m.board_load)}</td>
                        <td className="py-1.5 pr-2 whitespace-nowrap">{fmtUsd(m.est_cost_per_1k_usd)}</td>
                        <td className="py-1.5 whitespace-nowrap">{fmtMs(m.time_to_flag_ms_median)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p data-idai-note className="mt-2 text-[12px] leading-snug text-stone-500">
                  Honest note: DeepSeek alone matched SignalFire's P1 recall ({gc.tp}/{gc.p1_true}) at half the cost (
                  {fmtUsd(gc.est_cost_per_1k_usd)} vs {fmtUsd(ga.est_cost_per_1k_usd)} per 1,000), with lower latency
                  (median {fmtMs(gc.time_to_flag_ms_median)} vs {fmtMs(ga.time_to_flag_ms_median)}, p95{" "}
                  {fmtMs(gc.time_to_flag_ms_p95)} vs {fmtMs(ga.time_to_flag_ms_p95)}). The extra stages are insurance:
                  on Kerala they added {added} urgent posts to the board over the no-reviewer arm, and the reviewer
                  fixed {a.reviewer?.p1_fixed ?? 0} and lost {a.reviewer?.p1_lost ?? 0}.
                </p>
              </section>
            );
          })()}

          {summary?.speed && (() => {
            const sp = summary.speed!;
            const agg = sp.summary;
            const runs = sp.runs ?? [];
            const range = (r: [number, number] | undefined, fmt: (v: number) => string) =>
              r ? (r[0] === r[1] ? fmt(r[0]) : `${fmt(r[0])}–${fmt(r[1])}`) : "-";
            const modelRow = (label: string, key: "ultrafast" | "standard") => {
              if (agg) {
                const m = agg[key];
                return (
                  <tr key={key} className="border-b border-stone-100">
                    <td className="py-1.5 pr-2">{label}</td>
                    <td className="py-1.5 pr-2 whitespace-nowrap">{range(m.median_latency_ms_range, (v) => fmtMs(v))}</td>
                    <td className="py-1.5 pr-2 whitespace-nowrap">{range(m.p95_ms_range, (v) => fmtMs(v))}</td>
                    <td className="py-1.5 whitespace-nowrap">
                      {range(m.est_cost_per_1k_usd_range, (v) => fmtUsd(v, 3))}
                    </td>
                  </tr>
                );
              }
              const m = sp.results?.[key];
              if (!m) return null;
              return (
                <tr key={key} className="border-b border-stone-100">
                  <td className="py-1.5 pr-2">{label}</td>
                  <td className="py-1.5 pr-2 whitespace-nowrap">{fmtMs(m.latency_ms_median)}</td>
                  <td className="py-1.5 pr-2 whitespace-nowrap">{fmtMs(m.latency_ms_p95)}</td>
                  <td className="py-1.5 whitespace-nowrap">{fmtUsd(m.est_cost_per_1k_usd, 3)}</td>
                </tr>
              );
            };
            const bothOk = agg?.both_ok ?? sp.agreement?.both_ok ?? 0;
            const catAgree = agg?.category_agree ?? sp.agreement?.category_agree ?? 0;
            const p1Agree = agg?.p1_urgency_agree ?? sp.agreement?.p1_urgency_agree ?? 0;
            const nPerRun = sp.n_per_run ?? sp.runs?.[0]?.n ?? 100;
            const seeds = sp.seeds ?? runs.map((r) => r.seed);
            return (
              <section data-speed-section>
                <h3 className="mb-1 text-[13px] font-semibold tracking-wide text-stone-500 uppercase">
                  Ultra-fast vs standard DeepSeek — {nPerRun} Kerala test posts per run
                  {seeds.length ? ` (seed ${seeds.join(", ")})` : ""}
                </h3>
                <table className="w-full text-left text-[13px]">
                  <thead className="text-[12px] text-stone-500">
                    <tr className="border-b border-stone-200">
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Model</th>
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">Median</th>
                      <th className="py-1.5 pr-2 font-medium whitespace-nowrap">p95</th>
                      <th className="py-1.5 font-medium whitespace-nowrap">Est. $/1k</th>
                    </tr>
                  </thead>
                  <tbody>
                    {modelRow("deepseek-v4p1-flash-1214-ultrafast", "ultrafast")}
                    {modelRow("deepseek-v4p1-flash-1214 (standard)", "standard")}
                  </tbody>
                </table>
                {agg && runs.length > 0 && (
                  <p data-speed-runs className="mt-2 text-[12px] leading-snug text-stone-500">
                    {runs
                      .map(
                        (r) =>
                          `seed ${r.seed}: ultra-fast ${fmtMs(r.results.ultrafast.latency_ms_median)} (p95 ${fmtMs(r.results.ultrafast.latency_ms_p95)}) vs standard ${fmtMs(r.results.standard.latency_ms_median)} (p95 ${fmtMs(r.results.standard.latency_ms_p95)})`,
                      )
                      .join(" · ")}
                  </p>
                )}
                <p data-speed-note className="mt-2 text-[12px] leading-snug text-stone-500">
                  {agg
                    ? `${agg.runs} runs × ${nPerRun} posts (range shown across runs); `
                    : ""}
                  same category on {catAgree}/{bothOk} sampled posts, same P1 urgency on {p1Agree}/{bothOk}
                  {agg ? ` (all ${agg.total_samples} sampled posts)` : ""}.
                </p>
              </section>
            );
          })()}

          {summary?.routing && (
            <section data-routing-section>
              <h3 className="mb-1 text-[13px] font-semibold tracking-wide text-stone-500 uppercase">
                Models Nexus Auto chose — arm A, {summary.routing.messages.toLocaleString()} posts
              </h3>
              <table className="w-full text-left text-[13px]">
                <thead className="text-[12px] text-stone-500">
                  <tr className="border-b border-stone-200">
                    <th className="py-1.5 pr-2 font-medium">Stage</th>
                    <th className="py-1.5 pr-2 font-medium">Calls</th>
                    <th className="py-1.5 font-medium">Serving model</th>
                  </tr>
                </thead>
                <tbody>
                  {(
                    [
                      ["First pass (Auto, low effort)", summary.routing.first_pass],
                      ["Escalation (Auto, high effort)", summary.routing.escalation],
                      ["Claude reviewer (Anthropic API)", summary.routing.claude_reviewer],
                    ] as const
                  ).map(([label, stage]) => (
                    <tr key={label} className="border-b border-stone-100 align-top">
                      <td className="py-1.5 pr-2">{label}</td>
                      <td className="py-1.5 pr-2 whitespace-nowrap">{stage.calls.toLocaleString()}</td>
                      <td className="py-1.5">
                        {Object.entries(stage.by_model)
                          .map(([model, count]) => `${model} × ${count.toLocaleString()}`)
                          .join(" · ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p data-routing-total className="mt-2 text-[12px] leading-snug text-stone-500">
                {summary.routing.total_calls.toLocaleString()} calls in total; Claude reviewer{" "}
                {summary.routing.claude_reviewer.calls.toLocaleString()} calls (
                {(summary.routing.claude_reviewer.share_of_calls * 100).toFixed(1)}% of calls). First pass and
                escalation call Nexus Auto (model "auto"); the serving model is the model field Fireworks returns.
              </p>
            </section>
          )}

          <section>
            <h3 className="mb-1 text-[13px] font-semibold tracking-wide text-stone-500 uppercase">Notes</h3>
            <ul className="list-disc space-y-1 pl-5 text-[12px] leading-snug text-stone-600">
              <li>
                Locked configuration: prompt cat-v2, threshold 0.6, routing rule (a) (board if final P1, excluded
                category, or confidence below threshold), Claude reviewer on.
              </li>
              <li>Costs are estimates from public list prices, including published cached-input rates.</li>
              <li>
                {bench.comparisons.arm_a_missed_board_p1.count} true P1 posts did not reach the board in arm A; they
                are grouped by likely cause in results/summary.md.
              </li>
            </ul>
          </section>
        </div>
      </aside>
    </div>
  );
}
