import { StrictMode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { DATA_BASE, STATIC_MODE, boardHref, tryHref } from "./env";
import { displayText, fmtMs, plainLabel } from "./format";

interface SignalDecision {
  route: string;
  on_board: boolean;
  lane: string;
  predicted_label: string;
  predicted_priority: string | null;
  predicted_urgent: boolean;
  confidence: number;
  latency_ms: number;
  escalated: boolean;
  claude_reviewed: boolean;
}

interface QuizPost {
  id: string;
  text: string;
  human_label: string;
  human_urgent: boolean;
  signal: SignalDecision;
}

interface QuizData {
  seed: number;
  size: number;
  urgent_true: number;
  time_limit_seconds: number;
  source: string;
  posts: QuizPost[];
}

type Choice = "urgent" | "not_urgent";
type Phase = "intro" | "quiz" | "result";

const LANE_TITLE: Record<string, string> = {
  urgent_request: "Urgent request",
  injured: "Injured or dead",
  missing_found: "Missing or found",
  needs_human_check: "Needs human check",
  other_p2: "Other P2",
  background: "Background",
  excluded: "Excluded",
};

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function QuizPage() {
  const [quiz, setQuiz] = useState<QuizData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("intro");
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [remainingMs, setRemainingMs] = useState(0);
  const [elapsedSec, setElapsedSec] = useState(0);
  const startedAtRef = useRef<number>(0);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    const url = STATIC_MODE ? `${DATA_BASE}quiz.json` : "/api/quiz";
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((data: QuizData) => {
        setQuiz(data);
        setRemainingMs(data.time_limit_seconds * 1000);
      })
      .catch(() => setError("Could not load the quiz posts."));
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
    };
  }, []);

  const finish = useCallback(() => {
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    setElapsedSec((Date.now() - startedAtRef.current) / 1000);
    setPhase("result");
  }, []);

  const start = () => {
    if (!quiz) return;
    setChoices({});
    setPhase("quiz");
    startedAtRef.current = Date.now();
    setRemainingMs(quiz.time_limit_seconds * 1000);
    timerRef.current = window.setInterval(() => {
      const left = quiz.time_limit_seconds * 1000 - (Date.now() - startedAtRef.current);
      setRemainingMs(Math.max(0, left));
      if (left <= 0) finish();
    }, 100);
  };

  const totals = useMemo(() => {
    if (!quiz) return null;
    const posts = quiz.posts;
    const urgentTrue = posts.filter((p) => p.human_urgent);
    const yourCaught = urgentTrue.filter((p) => choices[p.id] === "urgent").length;
    const yourFlagged = posts.filter((p) => choices[p.id] === "urgent").length;
    const signalCaught = urgentTrue.filter((p) => p.signal.on_board).length;
    const signalFlagged = posts.filter((p) => p.signal.on_board).length;
    const signalMedian = median(posts.map((p) => p.signal.latency_ms));
    return { urgentTrue: urgentTrue.length, yourCaught, yourFlagged, signalCaught, signalFlagged, signalMedian };
  }, [quiz, choices]);

  const marked = Object.keys(choices).length;
  const allMarked = quiz ? marked === quiz.posts.length : false;
  const secondsLeft = Math.ceil(remainingMs / 1000);

  return (
    <div className="flex min-h-screen flex-col bg-stone-100 text-stone-800">
      <header className="flex items-center justify-between border-b border-stone-200 bg-white px-4 py-2">
        <h1 className="text-[15px] text-stone-900">
          <span className="font-semibold">SignalFire</span>
          <span className="text-stone-500"> · You vs SignalFire</span>
        </h1>
        <nav className="flex items-center gap-2 text-[13px]">
          <a href={boardHref} className="rounded border border-stone-300 bg-white px-3 py-1 text-stone-700 hover:bg-stone-100">
            Board
          </a>
          <a href={tryHref} className="rounded border border-stone-300 bg-white px-3 py-1 text-stone-700 hover:bg-stone-100">
            Try a post
          </a>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-5 text-[14px]">
        {error && <p className="rounded border border-stone-300 bg-white p-4 text-stone-700">{error}</p>}

        {quiz && phase === "intro" && (
          <section data-quiz-intro className="space-y-4 rounded-lg border border-stone-200 bg-white p-5">
            <h2 className="text-[18px] font-semibold text-stone-900">Can you beat SignalFire?</h2>
            <p>
              {quiz.size} real posts from the HumAID Kerala floods 2018 test split, sampled with a fixed seed
              ({quiz.seed}) and ordered by id; {quiz.urgent_true} of them are truly urgent (P1) in the human labels. Mark each post{" "}
              <span className="font-medium">urgent</span> or <span className="font-medium">not urgent</span> within{" "}
              {quiz.time_limit_seconds} seconds. Then see your calls next to SignalFire's recorded decisions and the
              human labels.
            </p>
            <p className="text-[13px] text-stone-500">
              Posts are shown as the board shows them (handles and URLs stripped). Nothing you click leaves this page.
            </p>
            <button
              data-quiz-start
              onClick={start}
              className="rounded border border-stone-800 bg-stone-800 px-4 py-1.5 font-medium text-white hover:bg-stone-700"
            >
              Start ({quiz.time_limit_seconds} s)
            </button>
          </section>
        )}

        {quiz && phase === "quiz" && (
          <section className="space-y-3">
            <div className="sticky top-0 z-10 flex items-center justify-between rounded-lg border border-stone-200 bg-white px-4 py-2">
              <span data-quiz-progress className="text-[13px] text-stone-600">
                {marked} / {quiz.posts.length} marked
              </span>
              <span data-quiz-timer className="font-mono text-[15px] font-semibold text-stone-900">
                {secondsLeft}s left
              </span>
              <button
                data-quiz-submit
                onClick={finish}
                disabled={!allMarked}
                title={allMarked ? "See your results" : "Mark every post first"}
                className="rounded border border-stone-800 bg-stone-800 px-3 py-1 text-[13px] font-medium text-white hover:bg-stone-700 disabled:cursor-not-allowed disabled:border-stone-300 disabled:bg-stone-200 disabled:text-stone-500"
              >
                See results
              </button>
            </div>
            {quiz.posts.map((post) => {
              const choice = choices[post.id];
              return (
                <article
                  key={post.id}
                  data-quiz-post={post.id}
                  className="rounded-lg border border-stone-200 bg-white p-3"
                >
                  <p className="text-[14px] leading-snug text-stone-800">{displayText(post.text)}</p>
                  <div className="mt-2 flex gap-2">
                    <button
                      data-quiz-urgent
                      aria-pressed={choice === "urgent"}
                      onClick={() => setChoices((c) => ({ ...c, [post.id]: "urgent" }))}
                      className={[
                        "rounded border px-3 py-1 text-[13px] font-medium",
                        choice === "urgent"
                          ? "border-amber-600 bg-amber-50 text-amber-900"
                          : "border-stone-300 bg-white text-stone-700 hover:bg-stone-100",
                      ].join(" ")}
                    >
                      Urgent
                    </button>
                    <button
                      data-quiz-not-urgent
                      aria-pressed={choice === "not_urgent"}
                      onClick={() => setChoices((c) => ({ ...c, [post.id]: "not_urgent" }))}
                      className={[
                        "rounded border px-3 py-1 text-[13px] font-medium",
                        choice === "not_urgent"
                          ? "border-stone-500 bg-stone-100 text-stone-900"
                          : "border-stone-300 bg-white text-stone-700 hover:bg-stone-100",
                      ].join(" ")}
                    >
                      Not urgent
                    </button>
                  </div>
                </article>
              );
            })}
          </section>
        )}

        {quiz && phase === "result" && totals && (
          <section data-quiz-result className="space-y-4">
            <div className="grid grid-cols-3 gap-3">
              <div data-quiz-total="caught" className="rounded-lg border border-stone-200 bg-white p-3">
                <div className="text-[12px] text-stone-500">Urgent caught</div>
                <div className="text-[15px] font-semibold text-stone-900">
                  You: {totals.yourCaught} / {totals.urgentTrue}
                </div>
                <div className="text-[13px] text-stone-600">
                  SignalFire: {totals.signalCaught} / {totals.urgentTrue} on the board
                </div>
              </div>
              <div data-quiz-total="flagged" className="rounded-lg border border-stone-200 bg-white p-3">
                <div className="text-[12px] text-stone-500">Posts flagged</div>
                <div className="text-[15px] font-semibold text-stone-900">
                  You: {totals.yourFlagged} / {quiz.size}
                </div>
                <div className="text-[13px] text-stone-600">
                  SignalFire: {totals.signalFlagged} / {quiz.size} on the board
                </div>
              </div>
              <div data-quiz-total="time" className="rounded-lg border border-stone-200 bg-white p-3">
                <div className="text-[12px] text-stone-500">Time</div>
                <div className="text-[15px] font-semibold text-stone-900">You: {elapsedSec.toFixed(1)} s</div>
                <div className="text-[13px] text-stone-600">
                  SignalFire: median {fmtMs(totals.signalMedian)} per post
                </div>
              </div>
            </div>

            <div className="overflow-hidden rounded-lg border border-stone-200 bg-white">
              <table className="w-full text-left text-[13px]">
                <thead className="bg-stone-50 text-[12px] text-stone-500">
                  <tr className="border-b border-stone-200">
                    <th className="px-3 py-2 font-medium">Post</th>
                    <th className="px-2 py-2 font-medium">You</th>
                    <th className="px-2 py-2 font-medium">SignalFire</th>
                    <th className="px-2 py-2 font-medium">Human label</th>
                  </tr>
                </thead>
                <tbody>
                  {quiz.posts.map((post) => {
                    const choice = choices[post.id];
                    const yourOk = post.human_urgent
                      ? choice === "urgent"
                      : choice === "not_urgent";
                    const signalOk = post.human_urgent
                      ? post.signal.on_board
                      : !post.signal.on_board;
                    return (
                      <tr key={post.id} data-quiz-row={post.id} className="border-b border-stone-100 align-top">
                        <td className="max-w-[320px] px-3 py-2 text-stone-800">{displayText(post.text)}</td>
                        <td className="px-2 py-2 whitespace-nowrap">
                          <span
                            data-quiz-your-call
                            className={[
                              "rounded border px-1.5 py-0.5",
                              yourOk ? "border-teal-200 bg-teal-50 text-teal-800" : "border-stone-300 bg-stone-100 text-stone-700",
                            ].join(" ")}
                          >
                            {choice === "urgent" ? "Urgent" : choice === "not_urgent" ? "Not urgent" : "—"}
                          </span>
                        </td>
                        <td className="px-2 py-2">
                          <span
                            data-quiz-signal
                            className={[
                              "rounded border px-1.5 py-0.5",
                              signalOk ? "border-teal-200 bg-teal-50 text-teal-800" : "border-stone-300 bg-stone-100 text-stone-700",
                            ].join(" ")}
                          >
                            {post.signal.on_board
                              ? `On board · ${LANE_TITLE[post.signal.lane] ?? post.signal.lane}`
                              : "Stored"}
                          </span>
                          <div className="mt-1 text-[12px] text-stone-500">
                            predicted {plainLabel(post.signal.predicted_label)} · {fmtMs(post.signal.latency_ms)}
                          </div>
                        </td>
                        <td className="px-2 py-2">
                          <span
                            data-quiz-human
                            className={[
                              "rounded border px-1.5 py-0.5",
                              post.human_urgent
                                ? "border-amber-300 bg-amber-50 text-amber-900"
                                : "border-stone-300 bg-white text-stone-700",
                            ].join(" ")}
                          >
                            {plainLabel(post.human_label)} · {post.human_urgent ? "urgent" : "not urgent"}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <button
              data-quiz-restart
              onClick={start}
              className="rounded border border-stone-300 bg-white px-3 py-1 text-[13px] text-stone-700 hover:bg-stone-100"
            >
              Play again
            </button>
          </section>
        )}
      </main>
      <footer
        data-quiz-footer
        className="border-t border-stone-200 bg-white px-4 py-2 text-center text-[11px] leading-snug text-stone-500"
      >
        Posts from HumAID (Alam et al., 2021), CC BY-NC-SA 4.0. Non-commercial research demo. Replay of recorded
        model outputs; no model is called on this page.
      </footer>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QuizPage />
  </StrictMode>,
);
