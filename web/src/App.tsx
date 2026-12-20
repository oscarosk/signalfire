import { useCallback, useEffect, useRef, useState } from "react";
import type { CardEvent, CounterEvent, FeedItem, Summary } from "./types";
import { displayText, fmtMs, fmtPct, fmtUsd, isSpecific } from "./format";
import CardView from "./components/CardView";
import DetailPanel from "./components/DetailPanel";
import ReportDrawer from "./components/ReportDrawer";

type Status = "idle" | "running" | "paused" | "done";
type QueueItem = { event: string; data: unknown };

// Static build (vite --mode static): the board plays a pre-recorded event file
// in the browser and reads summary data from JSON files; no server, no keys.
import { DATA_BASE, STATIC_MODE, quizHref, tryHref } from "./env";

const SPEEDS = [
  { label: "0.5×", mult: 0.5 },
  { label: "1×", mult: 1 },
  { label: "2×", mult: 2 },
  { label: "4×", mult: 4 },
  { label: "Max", mult: 25 },
] as const;

const BASE_RATE = 20; // posts per second at 1×
const TICK_MS = 50;

interface LaneDef {
  id: string;
  title: string;
  urgent?: boolean;
}

// Main-area columns: the urgent lane is wider, and Missing or found and Needs
// human check share one stacked column so everything fits 1280×720.
const LANE_COLUMNS: { widthClass: string; lanes: LaneDef[] }[] = [
  { widthClass: "flex-[1.65]", lanes: [{ id: "urgent_request", title: "Urgent request", urgent: true }] },
  { widthClass: "flex-1", lanes: [{ id: "injured", title: "Injured or dead" }] },
  {
    widthClass: "flex-1",
    lanes: [
      { id: "missing_found", title: "Missing or found" },
      { id: "needs_human_check", title: "Needs human check" },
    ],
  },
  { widthClass: "flex-1", lanes: [{ id: "other_board", title: "Low confidence — other" }] },
];

function laneOf(card: CardEvent): string {
  const known = ["urgent_request", "injured", "missing_found", "needs_human_check"];
  return known.includes(card.lane) ? card.lane : "other_board";
}

interface LaneProps {
  lane: LaneDef;
  cards: CardEvent[];
  decisions: Record<string, "confirmed" | "dismissed">;
  showLabels: boolean;
  expanded: boolean;
  onToggleExpand: () => void;
  onDecide: (id: string, decision: "confirmed" | "dismissed" | null) => void;
  onOpen: (card: CardEvent) => void;
}

function Lane({ lane, cards, decisions, showLabels, expanded, onToggleExpand, onDecide, onOpen }: LaneProps) {
  const laneCards = cards.filter((card) => laneOf(card) === lane.id);
  const specific = laneCards.filter(isSpecific);
  const general = laneCards.filter((card) => !isSpecific(card));
  const emptyText =
    lane.id === "needs_human_check"
      ? "No model errors in this run."
      : lane.id === "missing_found"
        ? "No missing-or-found posts in this replay."
        : "No cards yet.";
  return (
    <div
      data-lane-col={lane.id}
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-lg bg-stone-200/60"
    >
      <div className="flex shrink-0 items-center justify-between px-2.5 py-1.5">
        <h2
          className={[
            "flex items-center gap-1.5 text-[13px] font-semibold",
            lane.urgent ? "text-amber-800" : "text-stone-600",
          ].join(" ")}
        >
          {lane.urgent && <span className="inline-block h-2 w-2 rounded-full bg-amber-600" />}
          {lane.title}
        </h2>
        <span data-lane-count={lane.id} className="text-[12px] text-stone-500">
          {laneCards.length}
        </span>
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-x-hidden overflow-y-auto px-1.5 pb-2">
        {laneCards.length === 0 && <p className="px-1 text-[12px] text-stone-400">{emptyText}</p>}
        {specific.map((card) => (
          <CardView
            key={card.id}
            card={card}
            decision={decisions[card.id]}
            showLabel={showLabels}
            onDecide={onDecide}
            onOpen={onOpen}
          />
        ))}
        {general.length > 0 && (
          <div data-general-section={lane.id}>
            <button
              data-general-toggle={lane.id}
              aria-expanded={expanded}
              onClick={onToggleExpand}
              title={expanded ? "Collapse general cards" : "Expand general cards"}
              className="flex w-full items-center gap-1.5 py-1 text-[12px] font-medium text-stone-500 hover:text-stone-700"
            >
              <span className="h-px flex-1 bg-stone-300" />
              <span className="whitespace-nowrap">
                {expanded ? "▾" : "▸"} General appeals and reports ({general.length})
              </span>
              <span className="h-px flex-1 bg-stone-300" />
            </button>
            {expanded && (
              <div className="mt-1.5 space-y-2">
                {general.map((card) => (
                  <CardView
                    key={card.id}
                    card={card}
                    decision={decisions[card.id]}
                    showLabel={showLabels}
                    onDecide={onDecide}
                    onOpen={onOpen}
                  />
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export default function App() {
  const [mode, setMode] = useState<"cached" | "live">("cached");
  const staticRunRef = useRef(0);
  const [speedIdx, setSpeedIdx] = useState(1);
  const [status, setStatus] = useState<Status>("idle");
  const [feed, setFeed] = useState<FeedItem[]>([]);
  const [boarded, setBoarded] = useState<Set<string>>(new Set());
  const [cards, setCards] = useState<CardEvent[]>([]);
  const [counters, setCounters] = useState<CounterEvent | null>(null);
  const [decisions, setDecisions] = useState<Record<string, "confirmed" | "dismissed">>({});
  const [selected, setSelected] = useState<CardEvent | null>(null);
  const [reportOpen, setReportOpen] = useState(false);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [clientRate, setClientRate] = useState(0);
  const [showLabels, setShowLabels] = useState(false);
  const [caught, setCaught] = useState<{ caught: number; seen: number }>({ caught: 0, seen: 0 });
  const [expandedLanes, setExpandedLanes] = useState<Record<string, boolean>>({});

  const queueRef = useRef<QueueItem[]>([]);
  const esRef = useRef<EventSource | null>(null);
  const statusRef = useRef<Status>("idle");
  const multRef = useRef<number>(1);
  const carryRef = useRef(0);
  const appliedTimesRef = useRef<number[]>([]);

  useEffect(() => {
    statusRef.current = status;
  }, [status]);
  useEffect(() => {
    multRef.current = SPEEDS[speedIdx].mult;
  }, [speedIdx]);

  useEffect(() => {
    if (STATIC_MODE) {
      Promise.all([
        fetch(`${DATA_BASE}benchmark.json`).then((r) => r.json()),
        fetch(`${DATA_BASE}summary.md`).then((r) => r.text()),
        fetch(`${DATA_BASE}config.json`).then((r) => r.json()),
        fetch(`${DATA_BASE}specific_stats.json`).then((r) => r.json()),
        fetch(`${DATA_BASE}routing.json`).then((r) => r.json()),
        fetch(`${DATA_BASE}generalization.json`).then((r) => r.json()),
        fetch(`${DATA_BASE}speed.json`).then((r) => r.json()),
      ])
        .then(([benchmark, summary_md, config, specific_stats, routing, generalization, speed]) =>
          setSummary({ benchmark, summary_md, config, specific_stats, routing, generalization, speed }),
        )
        .catch(() => {});
      return;
    }
    fetch("/api/summary")
      .then((r) => r.json())
      .then(setSummary)
      .catch(() => {});
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setSelected(null);
        setReportOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const stopStream = useCallback(() => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
    queueRef.current = [];
    carryRef.current = 0;
  }, []);

  const resetState = useCallback(() => {
    setFeed([]);
    setBoarded(new Set());
    setCards([]);
    setCounters(null);
    setDecisions({});
    setSelected(null);
    setCaught({ caught: 0, seen: 0 });
    setExpandedLanes({});
    appliedTimesRef.current = [];
    setClientRate(0);
  }, []);

  const start = useCallback(
    (m: "cached" | "live", mult: number) => {
      stopStream();
      resetState();
      if (STATIC_MODE) {
        const run = ++staticRunRef.current;
        multRef.current = mult;
        setStatus("running");
        fetch(`${DATA_BASE}events.json`)
          .then((r) => r.json())
          .then((events: QueueItem[]) => {
            if (staticRunRef.current !== run) return; // superseded by a restart
            queueRef.current.push(...events);
          })
          .catch(() => {
            if (staticRunRef.current === run) setStatus("idle");
          });
        return;
      }
      const rate = Math.min(500, BASE_RATE * mult);
      const es = new EventSource(`/stream?mode=${m}&rate=${rate}`);
      for (const name of ["message", "card", "counter"]) {
        es.addEventListener(name, (ev) => {
          try {
            queueRef.current.push({ event: name, data: JSON.parse((ev as MessageEvent).data) });
          } catch {
            /* ignore malformed frame */
          }
        });
      }
      // Close the connection the moment "done" arrives: otherwise the
      // EventSource auto-reconnects when the server ends the stream and starts
      // feeding a second replay into the queue while the first is still draining.
      es.addEventListener("done", (ev) => {
        let data: unknown = {};
        try {
          data = JSON.parse((ev as MessageEvent).data);
        } catch {
          /* keep empty payload */
        }
        queueRef.current.push({ event: "done", data });
        es.close();
        if (esRef.current === es) esRef.current = null;
      });
      es.onerror = () => {
        // EventSource retries by itself; a closed stream is handled on "done".
      };
      esRef.current = es;
      multRef.current = mult;
      setStatus("running");
    },
    [resetState, stopStream],
  );

  // Playback pacer: drains the event queue at the selected speed so pause and
  // speed changes are instant without touching the server stream.
  useEffect(() => {
    const id = window.setInterval(() => {
      if (statusRef.current !== "running") return;
      carryRef.current += multRef.current; // messages per 50 ms tick at 1× = 1
      const n = Math.floor(carryRef.current);
      if (n <= 0) return;
      carryRef.current -= n;
      const items = queueRef.current.splice(0, n);
      if (items.length === 0) return;

      const newFeed: FeedItem[] = [];
      const newCards: CardEvent[] = [];
      let counter: CounterEvent | null = null;
      let done = false;
      let seenP1 = 0;
      let caughtP1 = 0;
      const now = performance.now();
      for (const it of items) {
        if (it.event === "message") {
          const msg = it.data as FeedItem;
          newFeed.push(msg);
          appliedTimesRef.current.push(now);
          if (msg.true_priority === "P1") seenP1 += 1;
        } else if (it.event === "card") {
          const card = it.data as CardEvent;
          newCards.push(card);
          if (card.true_priority === "P1") caughtP1 += 1;
        } else if (it.event === "counter") {
          counter = it.data as CounterEvent;
        } else if (it.event === "done") {
          done = true;
          break; // nothing after "done" belongs to this replay
        }
      }
      if (newFeed.length > 0) {
        setFeed((f) => [...[...newFeed].reverse(), ...f].slice(0, 250));
      }
      if (newCards.length > 0) {
        setCards((c) => [...[...newCards].reverse(), ...c]);
        setBoarded((prev) => {
          const s = new Set(prev);
          for (const card of newCards) s.add(card.id);
          return s;
        });
      }
      if (seenP1 > 0 || caughtP1 > 0) {
        setCaught((prev) => ({ caught: prev.caught + caughtP1, seen: prev.seen + seenP1 }));
      }
      if (counter) setCounters(counter);
      if (done) {
        if (esRef.current) {
          esRef.current.close();
          esRef.current = null;
        }
        setStatus("done");
      }
    }, TICK_MS);
    return () => window.clearInterval(id);
  }, []);

  // Client-side posts per second over a 1 s window.
  useEffect(() => {
    const id = window.setInterval(() => {
      const now = performance.now();
      appliedTimesRef.current = appliedTimesRef.current.filter((t) => now - t <= 1000);
      setClientRate(appliedTimesRef.current.length);
    }, 250);
    return () => window.clearInterval(id);
  }, []);

  const onStartPause = () => {
    if (status === "running") {
      setStatus("paused");
    } else if (status === "paused") {
      setStatus("running");
    } else {
      start(mode, SPEEDS[speedIdx].mult);
    }
  };

  const onSpeed = (idx: number) => {
    setSpeedIdx(idx);
    if (status === "running" || status === "paused") {
      start(mode, SPEEDS[idx].mult);
    }
  };

  const onMode = () => {
    const next = mode === "cached" ? "live" : "cached";
    stopStream();
    resetState();
    setStatus("idle");
    setMode(next);
  };

  const onDecide = (id: string, decision: "confirmed" | "dismissed" | null) => {
    setDecisions((prev) => {
      const next = { ...prev };
      if (decision === null) delete next[id];
      else next[id] = decision;
      return next;
    });
  };

  const c = counters;
  const split = c?.model_split;
  const totalCalls = split ? split.open + split.claude : 0;
  const openPct = split && totalCalls > 0 ? split.open / totalCalls : 0;
  const claudePct = split && totalCalls > 0 ? split.claude / totalCalls : 0;
  const fullA = summary?.benchmark?.arms?.A;

  const stats: { key: string; label: string; value: string; sub?: string; fullRun?: string }[] = [
    { key: "posts", label: "Posts processed", value: c ? c.messages_in.toLocaleString() : "0" },
    { key: "rate", label: "Posts / second", value: clientRate.toFixed(clientRate < 10 ? 1 : 0) },
    {
      key: "cards",
      label: "Cards on the board",
      value: c ? c.cards.toLocaleString() : "0",
      sub: "for a human to check",
    },
    {
      key: "share",
      label: "Share sent to a human",
      value: c ? fmtPct(c.board_share) : "0.0%",
      sub: c ? `${c.cards}/${c.messages_in}` : undefined,
      fullRun: fullA ? `full run: ${fmtPct(fullA.board_load)}` : undefined,
    },
    {
      key: "median",
      label: "Median time to flag",
      value: c ? fmtMs(c.p50_flag_ms) : "-",
      sub: c ? `p95 ${fmtMs(c.p95_flag_ms)}` : undefined,
      fullRun: fullA ? `full run: ${fmtMs(fullA.time_to_flag_ms_median)}` : undefined,
    },
    {
      key: "split",
      label: "Model split",
      value: split ? `${Math.round(openPct * 100)}% / ${Math.round(claudePct * 100)}%` : "-",
      sub: split ? `${split.open.toLocaleString()} open · ${split.claude.toLocaleString()} Claude` : undefined,
    },
    {
      key: "cost",
      label: "Estimated cost so far",
      value: c ? fmtUsd(c.est_cost_usd) : "$0.00",
      sub: "public list prices",
    },
  ];
  if (showLabels) {
    stats.push({
      key: "caught",
      label: "Truly urgent caught",
      value: `${caught.caught} / ${caught.seen}`,
      sub: fullA ? `so far · final ${fullA.p1_on_board} / ${fullA.p1_true}` : "so far",
    });
  }

  const startLabel =
    status === "running"
      ? "Pause"
      : status === "paused"
        ? "Resume"
        : status === "done"
          ? "Replay again"
          : "Start replay";

  return (
    <div className="flex h-screen flex-col overflow-x-hidden bg-stone-100 text-stone-800">
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-stone-200 bg-white px-4 py-2">
        <h1
          className="truncate text-[15px] text-stone-900"
          title="SignalFire · Kerala floods, August 2018 (replay of real, human-labeled posts)"
        >
          <span className="font-semibold">SignalFire</span>
          <span className="text-stone-500"> · Kerala floods, August 2018 (replay)</span>
        </h1>
        <div className="flex shrink-0 items-center gap-2 text-[13px]">
          {STATIC_MODE ? (
            <span
              data-mode-badge
              title="Pre-recorded replay; no server and no model calls"
              className="flex items-center gap-1.5 rounded-full border border-stone-300 bg-stone-50 px-2.5 py-1 font-medium text-stone-700"
            >
              <span className="inline-block h-1.5 w-1.5 rounded-full bg-stone-400" />
              Static replay
            </span>
          ) : (
            <button
              onClick={onMode}
              title="Switch between cached replay and live pipeline"
              className={[
                "flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium",
                mode === "cached"
                  ? "border-stone-300 bg-stone-50 text-stone-700 hover:bg-stone-100"
                  : "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100",
              ].join(" ")}
            >
              <span
                className={[
                  "inline-block h-1.5 w-1.5 rounded-full",
                  mode === "cached" ? "bg-stone-400" : "bg-amber-600",
                ].join(" ")}
              />
              {mode === "cached" ? "Cached" : "Live"}
            </button>
          )}
          <label className="flex items-center gap-1 text-stone-500">
            Speed
            <select
              value={speedIdx}
              onChange={(e) => onSpeed(Number(e.target.value))}
              className="rounded border border-stone-300 bg-white px-1.5 py-1 text-stone-800"
            >
              {SPEEDS.map((s, i) => (
                <option key={s.label} value={i}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <button
            onClick={onStartPause}
            className="rounded border border-stone-800 bg-stone-800 px-3 py-1 text-white hover:bg-stone-700"
          >
            {startLabel}
          </button>
          <button
            onClick={() => setShowLabels((v) => !v)}
            aria-pressed={showLabels}
            className={[
              "rounded border px-3 py-1",
              showLabels
                ? "border-stone-800 bg-stone-800 text-white hover:bg-stone-700"
                : "border-stone-300 bg-white text-stone-700 hover:bg-stone-100",
            ].join(" ")}
          >
            Human labels
          </button>
          <a
            href={quizHref}
            data-nav="you-vs-signalfire"
            className="rounded border border-stone-300 bg-white px-3 py-1 text-stone-700 hover:bg-stone-100"
          >
            You vs SignalFire
          </a>
          <a
            href={tryHref}
            data-nav="try-a-post"
            className="rounded border border-stone-300 bg-white px-3 py-1 text-stone-700 hover:bg-stone-100"
          >
            Try a post
          </a>
          <button
            onClick={() => setReportOpen(true)}
            className="rounded border border-stone-300 bg-white px-3 py-1 text-stone-700 hover:bg-stone-100"
          >
            Report card
          </button>
        </div>
      </header>

      <section
        className={[
          "grid shrink-0 gap-2 border-b border-stone-200 bg-white px-4 py-2",
          showLabels ? "grid-cols-8" : "grid-cols-7",
        ].join(" ")}
      >
        {stats.map((s) => (
          <div
            key={s.key}
            data-stat={s.key}
            className="min-w-0 rounded-md border border-stone-200 bg-stone-50 px-2.5 py-1.5"
          >
            <div data-label className="truncate text-[12px] text-stone-500">
              {s.label}
            </div>
            <div data-value className="truncate text-[16px] font-semibold text-stone-900">
              {s.value}
            </div>
            <div data-sub className="h-4 truncate text-[11px] text-stone-500">
              {s.sub ?? ""}
            </div>
            {s.fullRun && (
              <div data-fullrun className="truncate text-[11px] text-stone-400">
                {s.fullRun}
              </div>
            )}
          </div>
        ))}
      </section>

      <main className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
        <aside className="flex w-[250px] shrink-0 flex-col border-r border-stone-200 bg-white">
          <div className="flex items-center justify-between border-b border-stone-100 px-3 py-2">
            <h2 className="text-[13px] font-semibold tracking-wide text-stone-500 uppercase">Incoming feed</h2>
            <span className="text-[12px] text-stone-400">{c ? c.messages_in.toLocaleString() : 0}</span>
          </div>
          <div className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto px-2 py-1.5">
            {feed.length === 0 && (
              <p className="px-1 py-2 text-[13px] text-stone-400">
                {status === "idle" ? "Press Start replay." : "Waiting for posts…"}
              </p>
            )}
            {feed.map((item) => {
              const shown = displayText(item.display_text ?? item.text);
              return (
                <div
                  key={item.id}
                  title={shown}
                  className={[
                    "mb-1.5 rounded border-l-2 px-2 py-1 text-[13px] leading-snug",
                    boarded.has(item.id)
                      ? "border-l-amber-600 bg-stone-50 text-stone-800"
                      : "border-l-transparent text-stone-400 opacity-60",
                  ].join(" ")}
                >
                  <span className="line-clamp-2">{shown}</span>
                </div>
              );
            })}
          </div>
        </aside>

        <section className="flex min-h-0 min-w-0 flex-1 gap-2 overflow-hidden p-2">
          {LANE_COLUMNS.map((col) => (
            <div
              key={col.lanes[0].id}
              className={["flex min-h-0 min-w-0 flex-col gap-2", col.widthClass].join(" ")}
            >
              {col.lanes.map((lane) => (
                <Lane
                  key={lane.id}
                  lane={lane}
                  cards={cards}
                  decisions={decisions}
                  showLabels={showLabels}
                  expanded={expandedLanes[lane.id] ?? true}
                  onToggleExpand={() =>
                    setExpandedLanes((prev) => ({ ...prev, [lane.id]: !(prev[lane.id] ?? true) }))
                  }
                  onDecide={onDecide}
                  onOpen={setSelected}
                />
              ))}
            </div>
          ))}
        </section>
      </main>

      <DetailPanel card={selected} onClose={() => setSelected(null)} />
      <ReportDrawer open={reportOpen} summary={summary} onClose={() => setReportOpen(false)} />
      {STATIC_MODE && (
        <footer
          data-static-footer
          className="shrink-0 border-t border-stone-200 bg-white px-4 py-1.5 text-center text-[11px] leading-snug text-stone-500"
        >
          Posts from HumAID (Alam et al., 2021), CC BY-NC-SA 4.0. Non-commercial research demo. Replay of
          recorded model outputs; no model is called on this page.
        </footer>
      )}
    </div>
  );
}
