"""Judge self-check: run pytest and verify the headline numbers in results/
against README.md, printing a pass/fail table.

    python scripts/check_judge.py [--skip-pytest]

Reads results/benchmark.json, results/generalization.json, results/speed.json
and results/routing.json; no API keys and no dataset needed. Exits non-zero if
any check fails.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
README = ROOT / "README.md"
JUDGE = ROOT / "JUDGE.md"
GIF = ROOT / "docs" / "demo.gif"
LIVE_URL = "https://signalfire-triage.vercel.app"


def load(name: str) -> dict[str, Any]:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-pytest", action="store_true")
    args = parser.parse_args()

    readme = README.read_text(encoding="utf-8")
    judge = JUDGE.read_text(encoding="utf-8") if JUDGE.exists() else ""
    bench = load("benchmark.json")
    gen = load("generalization.json")
    speed = load("speed.json")
    routing = load("routing.json")

    rows: list[tuple[str, str, str, bool]] = []

    def check(name: str, expected: str, ok: bool) -> None:
        rows.append((name, expected, "PASS" if ok else "FAIL", ok))

    if args.skip_pytest:
        check("pytest", "skipped", True)
    else:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=ROOT, text=True, capture_output=True,
        )
        last = next(
            (line.strip() for line in reversed(proc.stdout.splitlines()) if line.strip()),
            "",
        )
        check("pytest", last or f"exit {proc.returncode}", proc.returncode == 0)

    # Kerala full test (arm A)
    a = bench["arms"]["A"]
    check(
        "Kerala arm A urgent on board",
        f"{a['p1_on_board']}/{a['p1_true']}",
        f"{a['p1_on_board']}/{a['p1_true']}" in readme,
    )
    board_pct = f"{a['board_load'] * 100:.1f}%"
    check("Kerala board load", board_pct, board_pct in readme)
    median_s = f"{a['time_to_flag_ms_median'] / 1000:.1f} s"
    check("Kerala median time to flag", median_s, median_s in readme)
    cost_a = f"${a['est_cost_per_1k_usd']:.2f}"
    check("Kerala arm A cost / 1k", cost_a, cost_a in readme)
    recall_a = f"{a['p1_recall']:.3f} ({a['tp']}/{a['p1_true']})"
    check("Kerala arm A P1 recall", recall_a, recall_a in readme)

    # Same-600 subset: A vs B vs C
    sub = bench["comparisons"]["same_subset_600_seed42"]["arms"]
    for arm, label in (("A", "SignalFire"), ("B", "Claude alone"), ("C", "DeepSeek alone")):
        cost = f"${sub[arm]['est_cost_per_1k_usd']:.2f}"
        check(f"Same-600 {label} cost / 1k", cost, cost in readme)

    # Generalization: Cyclone Idai 2019
    ga = gen["arms"]["A"]
    gc = gen["arms"]["C"]
    gen_on_board = f"{ga['p1_on_board']}/{ga['p1_true']}"
    gen_load = f"{ga['board_load'] * 100:.1f}%"
    check("Idai arm A urgent on board", gen_on_board, gen_on_board in readme)
    check("Idai board load", gen_load, gen_load in readme)
    gen_c_recall = f"{gc['tp']}/{gc['p1_true']}"
    check("Idai arm C urgent matched", gen_c_recall, gen_c_recall in readme)
    gen_c_cost = f"${gc['est_cost_per_1k_usd']:.2f}"
    check("Idai arm C cost / 1k", gen_c_cost, gen_c_cost in readme)
    check(
        "Idai honest note (DeepSeek alone matched at half cost)",
        "matched SignalFire's P1 recall on Idai" in readme,
        "matched SignalFire's P1 recall on Idai" in readme,
    )
    check(
        "Tuning statement (dev only, tests never used)",
        "dev" in readme and "never used" in readme,
        "dev" in readme and "never used" in readme,
    )
    reviewer = a["reviewer"]
    check(
        "Reviewer fixed / lost",
        f"fixed {reviewer['p1_fixed']} true urgent posts while losing {reviewer['p1_lost']}",
        f"fixed {reviewer['p1_fixed']} true urgent posts while losing {reviewer['p1_lost']}" in readme,
    )

    # Ultra-fast vs standard speed
    uf = speed["results"]["ultrafast"]
    st = speed["results"]["standard"]
    uf_med = f"{round(uf['latency_ms_median']):,} ms"
    st_med = f"{round(st['latency_ms_median']):,} ms"
    uf_p95 = f"{round(uf['latency_ms_p95']):,} ms"
    st_p95 = f"{round(st['latency_ms_p95']):,} ms"
    uf_cost = f"${uf['est_cost_per_1k_usd']:.3f}"
    st_cost = f"${st['est_cost_per_1k_usd']:.3f}"
    check("Ultra-fast median latency", uf_med, uf_med in readme)
    check("Standard median latency", st_med, st_med in readme)
    check("Ultra-fast p95 latency", uf_p95, uf_p95 in readme)
    check("Standard p95 latency", st_p95, st_p95 in readme)
    check("Ultra-fast cost / 1k", uf_cost, uf_cost in readme)
    check("Standard cost / 1k", st_cost, st_cost in readme)
    ag = speed["agreement"]
    cat_agree = f"{ag['category_agree']}/{ag['both_ok']}"
    p1_agree = f"{ag['p1_urgency_agree']}/{ag['both_ok']}"
    check("Speed category agreement", cat_agree, cat_agree in readme)
    check("Speed P1 urgency agreement", p1_agree, p1_agree in readme)

    # Routing counts
    check("Routing total calls", f"{routing['total_calls']:,}", f"{routing['total_calls']:,}" in readme)
    check("Routing first-pass calls", f"{routing['first_pass']['calls']:,}",
          f"{routing['first_pass']['calls']:,}" in readme)
    check("Routing escalation calls", f"{routing['escalation']['calls']:,}",
          f"{routing['escalation']['calls']:,}" in readme)
    check("Routing Claude calls", str(routing["claude_reviewer"]["calls"]),
          f"claude-sonnet-5-5 {routing['claude_reviewer']['calls']}" in readme)
    uf_first = routing["first_pass"]["by_model"].get("deepseek-v4p1-flash-1214-ultrafast", 0)
    check("Routing ultra-fast first pass", f"{uf_first:,}", f"{uf_first:,}" in readme)
    uf_esc = routing["escalation"]["by_model"].get("deepseek-v4p1-flash-1214-ultrafast", 0)
    check("Routing ultra-fast escalation", f"{uf_esc:,}", f"{uf_esc:,}" in readme)
    open_share = round((routing["first_pass"]["calls"] + routing["escalation"]["calls"])
                       / routing["total_calls"] * 100)
    check("Nexus Auto open-model share", f"{open_share}%", f"**{open_share}%**" in readme)

    # Limits and evidence
    missed = bench["comparisons"]["arm_a_missed_board_p1"]["count"]
    check("Missed Kerala urgent posts", str(missed), f"{missed} Kerala urgent posts" in readme)
    board_urgent_pct = round(a["p1_on_board"] / a["board"] * 100)
    check("Board cards truly urgent", f"{board_urgent_pct}%", f"{board_urgent_pct}% of board cards" in readme)
    check("Live demo URL in README", LIVE_URL, LIVE_URL in readme)
    check("Live demo URL in JUDGE.md", LIVE_URL, LIVE_URL in judge)
    gif_ok = GIF.exists() and 0 < GIF.stat().st_size < 8 * 1024 * 1024
    gif_size = f"{GIF.stat().st_size / 1024 / 1024:.2f} MB" if GIF.exists() else "missing"
    check("docs/demo.gif present and under 8 MB", gif_size, gif_ok)
    check("README embeds docs/demo.gif", "docs/demo.gif", "docs/demo.gif" in readme)
    check("HumAID citation and licence", "CC BY-NC-SA 4.0", "CC BY-NC-SA 4.0" in readme)
    check("AI disclosure", "Claude Code through Fireworks Nexus",
          "Claude Code through Fireworks Nexus" in readme)

    # README wording fixes and the three new features
    fail_safe_phrase = "a model failure never silently drops a post: it goes to the Needs human check lane"
    check("User value: fail-safe wording", "model failure -> Needs human check",
          fail_safe_phrase in readme)
    same_600 = (
        f"{sub['A']['p1_on_board']}/{sub['A']['p1_true']}"
    )
    same_600_compare = (
        f"({same_600}) with fewer posts to read "
        f"({sub['A']['board_load'] * 100:.1f}% vs {sub['B']['board_load'] * 100:.1f}%) "
        f"at about half the cost (${sub['A']['est_cost_per_1k_usd']:.2f} vs ${sub['B']['est_cost_per_1k_usd']:.2f} per 1,000)"
    )
    check("User value: same-600 vs Claude alone", same_600_compare, same_600_compare in readme)
    idai_latency = (
        f"median {gc['time_to_flag_ms_median'] / 1000:.1f} s vs "
        f"{ga['time_to_flag_ms_median'] / 1000:.1f} s, p95 "
        f"{gc['time_to_flag_ms_p95'] / 1000:.1f} s vs {ga['time_to_flag_ms_p95'] / 1000:.1f} s"
    )
    check("Idai note: measured latency", idai_latency, idai_latency in readme)
    check("Nepal figures (ADRC, 6 Sep)", "1,341 bodies recovered and 4,996 people on the missing list",
          "1,341 bodies recovered and 4,996 people on the missing list" in readme)
    check("Softened non-English note", "splits contain no posts with that label",
          "splits contain no posts with that label" in readme)
    check("Operational section", "Use it in a real operation", "## Use it in a real operation" in readme)
    check("Sample CSV of invented messages", "examples/sample_messages_invented.csv",
          "examples/sample_messages_invented.csv" in readme)
    check("Quiz page exists", "web/you-vs-signalfire.html", (ROOT / "web" / "you-vs-signalfire.html").exists())
    check("Try page exists", "web/try.html", (ROOT / "web" / "try.html").exists())
    check("Serverless function exists", "serverless/try.js", (ROOT / "serverless" / "try.js").exists())
    check("Try-a-post privacy note", "Your text is sent to Fireworks for classification and not stored.",
          "Your text is sent to Fireworks for classification and not stored." in (ROOT / "web" / "src" / "try.tsx").read_text(encoding="utf-8"))

    width = max(len(r[0]) for r in rows)
    print(f"{'Check':<{width}}  {'Expected':<38}  Result")
    print(f"{'-' * width}  {'-' * 38}  ------")
    for name, expected, status, _ in rows:
        print(f"{name:<{width}}  {expected:<38}  {status}")
    failed = [r for r in rows if not r[3]]
    print(f"\n{len(rows) - len(failed)}/{len(rows)} checks passed"
          + ("" if not failed else f"; {len(failed)} FAILED"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
