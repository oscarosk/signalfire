// End-to-end browser test of the SignalFire demo (headless, 1280x720).
//
// Start the demo server first (python scripts/demo.py), then:
//   BROWSER_PATH="/path/to/chrome-or-edge" npm run e2e
// BROWSER_PATH is a Chrome/Chromium/Edge executable; if unset, common install
// locations are tried. DEMO_URL overrides http://127.0.0.1:8000.
//
// It runs the full cached replay three times, checks the on-screen counters
// against results/benchmark.json (including the faint "full run:" lines), the
// Specific / "General appeals and reports" split, the Human labels toggle and
// "Truly urgent caught" counter, hidden http fragments and mojibake, the
// 1280x720 layout (no horizontal scrollbar, wider urgent lane, stacked lanes,
// 4-line card clamp), the detail panel for every card kind, Confirm/Dismiss,
// the report drawer and console/page errors. Screenshots go to web/e2e/shots
// (git-ignored).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");
const SHOTS = path.join(HERE, "shots");
const BASE = process.env.DEMO_URL || "http://127.0.0.1:8000";

function browserPath() {
  const candidates = [
    process.env.BROWSER_PATH,
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].filter(Boolean);
  const found = candidates.find((p) => fs.existsSync(p));
  if (!found) {
    console.error(
      "No Chrome/Edge executable found. Set BROWSER_PATH to a Chrome or Edge binary, e.g.\n" +
        '  BROWSER_PATH="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" npm run e2e',
    );
    process.exit(2);
  }
  return found;
}

fs.mkdirSync(SHOTS, { recursive: true });
const bench = JSON.parse(fs.readFileSync(path.join(ROOT, "results", "benchmark.json"), "utf8"));
const A = bench.arms.A;
const SPECIFIC = bench.comparisons.arm_a_board_p1_specific;

const browser = await puppeteer.launch({
  executablePath: browserPath(),
  headless: true,
  args: ["--no-sandbox", "--disable-gpu", "--window-size=1280,720"],
});
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 720, deviceScaleFactor: 1 });

const consoleErrors = [];
const pageErrors = [];
page.on("console", (m) => {
  if (m.type() === "error") consoleErrors.push(m.text());
});
page.on("pageerror", (e) => pageErrors.push(String(e)));
// ERR_ABORTED is the client closing the EventSource on "done" or restart: not an error.
page.on("requestfailed", (r) => {
  const err = r.failure()?.errorText || "";
  if (!err.includes("ERR_ABORTED")) consoleErrors.push(`requestfailed ${r.url()} ${err}`);
});

const failures = [];
function check(cond, msg) {
  if (!cond) failures.push(msg);
  console.log(`${cond ? "PASS" : "FAIL"}: ${msg}`);
}

await page.goto(`${BASE}/`, { waitUntil: "networkidle0" });
await page.waitForSelector("button");
await page.screenshot({ path: path.join(SHOTS, "01_initial.png") });

async function clickHeaderButton(text) {
  return page.evaluate((text) => {
    const btn = [...document.querySelectorAll("header button")].find(
      (b) => (b.textContent || "").trim() === text,
    );
    if (!btn) return false;
    btn.click();
    return true;
  }, text);
}
async function clickStart() {
  const clicked = await page.evaluate(() => {
    const btn = [...document.querySelectorAll("header button")].find((b) =>
      /Start replay|Replay again/.test(b.textContent || ""),
    );
    if (!btn) return false;
    btn.click();
    return true;
  });
  if (!clicked) throw new Error("start button not found");
}
async function selectSpeed(label) {
  await page.evaluate((label) => {
    const sel = document.querySelector("header select");
    const opt = [...sel.options].find((o) => o.textContent.trim() === label);
    sel.value = opt.value;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }, label);
}
async function readStats() {
  return page.evaluate(() => {
    const out = {};
    for (const el of document.querySelectorAll("[data-stat]")) {
      out[el.getAttribute("data-stat")] = {
        label: el.querySelector("[data-label]")?.textContent?.trim(),
        value: el.querySelector("[data-value]")?.textContent?.trim(),
        sub: el.querySelector("[data-sub]")?.textContent?.trim(),
        fullRun: el.querySelector("[data-fullrun]")?.textContent?.trim(),
      };
    }
    return out;
  });
}
async function laneCounts() {
  return page.evaluate(() => {
    const out = {};
    for (const el of document.querySelectorAll("[data-lane-count]")) {
      out[el.getAttribute("data-lane-count")] = Number(el.textContent);
    }
    return out;
  });
}
async function waitDone(timeout = 180000) {
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("header button")].some(
        (b) => (b.textContent || "").trim() === "Replay again",
      ),
    { timeout },
  );
  // let the last counter tick flush
  await new Promise((r) => setTimeout(r, 400));
}

const expected = {
  posts: A.n.toLocaleString("en-US"),
  cards: A.board.toLocaleString("en-US"),
  share: `${(A.board_load * 100).toFixed(1)}%`,
  cost: `$${A.est_cost_usd.toFixed(2)}`,
  fullShare: `full run: ${(A.board_load * 100).toFixed(1)}%`,
  fullMedian: `full run: ${A.time_to_flag_ms_median < 1000 ? Math.round(A.time_to_flag_ms_median) + " ms" : (A.time_to_flag_ms_median / 1000).toFixed(1) + " s"}`,
};

for (let run = 1; run <= 3; run++) {
  if (run === 2) {
    // Turn on the human-labels overlay for runs 2 and 3.
    const toggled = await clickHeaderButton("Human labels");
    check(toggled, "Human labels toggle exists");
  }
  if (run > 1) await page.evaluate(() => document.querySelector("[data-lane-col]")?.scrollTo?.(0, 0));
  await selectSpeed(run === 3 ? "4×" : "Max");
  await clickStart();
  if (run === 3) {
    // Watch every feed text that passes through the left column during this run.
    await page.evaluate(() => {
      window.__seenFeed = new Set();
      window.__feedWatcher = setInterval(() => {
        for (const el of document.querySelectorAll("aside .line-clamp-2")) {
          window.__seenFeed.add(el.textContent || "");
        }
      }, 100);
    });
    await new Promise((r) => setTimeout(r, 7000));
    await page.screenshot({ path: path.join(SHOTS, "02_midrun.png") });
  }
  await waitDone();
  if (run === 3) await page.evaluate(() => clearInterval(window.__feedWatcher));
  const stats = await readStats();
  const lanes = await laneCounts();
  console.log(`run ${run}:`, JSON.stringify(stats), JSON.stringify(lanes));
  check(stats.posts.value === expected.posts, `run ${run}: posts processed ${stats.posts.value} == ${expected.posts}`);
  check(stats.cards.value === expected.cards, `run ${run}: cards on the board ${stats.cards.value} == ${expected.cards}`);
  check(
    stats.cards.label === "Cards on the board" && stats.cards.sub === "for a human to check",
    `run ${run}: cards counter is labelled "Cards on the board" / "for a human to check"`,
  );
  check(stats.share.value === expected.share, `run ${run}: share to human ${stats.share.value} == ${expected.share}`);
  check(
    stats.share.fullRun === expected.fullShare,
    `run ${run}: share full-run line "${stats.share.fullRun}" == "${expected.fullShare}"`,
  );
  check(
    stats.median.fullRun === expected.fullMedian,
    `run ${run}: median full-run line "${stats.median.fullRun}" == "${expected.fullMedian}"`,
  );
  check(
    Math.abs(parseFloat(stats.cost.value.replace("$", "")) - A.est_cost_usd) < 0.006,
    `run ${run}: est cost ${stats.cost.value} == $${A.est_cost_usd.toFixed(2)}`,
  );
  const laneTotal = Object.values(lanes).reduce((a, b) => a + b, 0);
  check(laneTotal === A.board, `run ${run}: lane card total ${laneTotal} == ${A.board}`);
  check(lanes.urgent_request > 0 && lanes.injured > 0 && lanes.missing_found > 0 && lanes.other_board > 0,
    `run ${run}: lanes populated ${JSON.stringify(lanes)}`);
  if (run >= 2) {
    check(
      stats.caught && stats.caught.label === "Truly urgent caught" && stats.caught.value === `${A.p1_on_board} / ${A.p1_true}`,
      `run ${run}: "Truly urgent caught" counter ${stats.caught?.value} == ${A.p1_on_board} / ${A.p1_true}`,
    );
    check(
      stats.caught?.sub?.includes(`final ${A.p1_on_board} / ${A.p1_true}`),
      `run ${run}: caught counter notes final ${A.p1_on_board} / ${A.p1_true}`,
    );
  }
  await page.screenshot({ path: path.join(SHOTS, `03_done_run${run}.png`) });
}

// ---------------------------------------------------------------- human labels
const labels = await page.evaluate(() => {
  const chips = [...document.querySelectorAll("[data-human-label]")].map((el) => el.textContent || "");
  return {
    total: chips.length,
    agrees: chips.filter((t) => t.includes("· agrees")).length,
    disagrees: chips.filter((t) => t.includes("· disagrees")).length,
    sample: chips.slice(0, 3),
  };
});
check(labels.total > 0 && labels.agrees > 0 && labels.disagrees > 0,
  `human-label chips shown on cards (${labels.agrees} agree, ${labels.disagrees} disagree)`);
check(labels.sample.every((t) => t.startsWith("Human label: ")), `label chip format: ${JSON.stringify(labels.sample[0])}`);
await clickHeaderButton("Human labels"); // turn back off

// ---------------------------------------------------------------- specific vs general
const collapsed = await page.evaluate(() => {
  const cards = [...document.querySelectorAll("[data-card-id]")];
  return {
    total: cards.length,
    specific: cards.filter((c) => c.getAttribute("data-specific") === "true").length,
    generalVisible: cards.filter((c) => c.getAttribute("data-specific") === "false").length,
  };
});
check(collapsed.specific === SPECIFIC.cards_specific && collapsed.generalVisible === 0,
  `collapsed lanes show ${collapsed.specific} specific cards first, ${collapsed.generalVisible} general visible (benchmark: ${SPECIFIC.cards_specific})`);

const generalInfo = await page.evaluate(() => {
  const toggles = [...document.querySelectorAll("[data-general-toggle]")];
  const orderOk = toggles.every((t) => {
    let prev = t.closest("[data-general-section]").previousElementSibling;
    while (prev) {
      if (prev.matches("[data-card-id]") && prev.getAttribute("data-specific") !== "true") return false;
      prev = prev.previousElementSibling;
    }
    return true;
  });
  const counts = toggles.map((t) => {
    const m = (t.textContent || "").match(/General appeals and reports \((\d+)\)/);
    return m ? Number(m[1]) : -1;
  });
  return { count: toggles.length, orderOk, general: counts.reduce((a, b) => a + b, 0), titles: toggles.map((t) => t.textContent.trim()) };
});
check(generalInfo.count > 0 && generalInfo.general === SPECIFIC.cards_total - SPECIFIC.cards_specific,
  `general sections: ${generalInfo.count} lanes, ${generalInfo.general} general cards == ${SPECIFIC.cards_total - SPECIFIC.cards_specific}`);
check(generalInfo.orderOk, "specific cards come before each General appeals and reports section");
check(generalInfo.titles.every((t) => /General appeals and reports \(\d+\)/.test(t)), `toggle labels: ${JSON.stringify(generalInfo.titles)}`);

// expand every general section
await page.evaluate(() => {
  for (const t of document.querySelectorAll("[data-general-toggle]")) t.click();
});
await new Promise((r) => setTimeout(r, 300));
const expanded = await page.evaluate(() => {
  const cards = [...document.querySelectorAll("[data-card-id]")];
  return {
    total: cards.length,
    specific: cards.filter((c) => c.getAttribute("data-specific") === "true").length,
    general: cards.filter((c) => c.getAttribute("data-specific") === "false").length,
  };
});
check(
  expanded.total === SPECIFIC.cards_total && expanded.specific === SPECIFIC.cards_specific,
  `expanded lanes render all ${expanded.total} cards (${expanded.specific} specific + ${expanded.general} general)`,
);
await page.screenshot({ path: path.join(SHOTS, "07_general_expanded.png") });

// ---------------------------------------------------------------- display-only cleanup
const rendered = await page.evaluate(() => ({
  cardTexts: [...document.querySelectorAll("[data-card-id] > p:first-of-type")].map((el) => el.textContent || ""),
  seenFeed: [...(window.__seenFeed || [])],
  mojibakeCard: document.querySelector('[data-card-id="1030394595727892480"]')?.textContent || "",
}));
check(
  rendered.cardTexts.length > 0 && rendered.cardTexts.every((t) => !/\bhttps?\b/i.test(t)),
  `no bare http/https fragments in ${rendered.cardTexts.length} rendered cards`,
);
const airfare = rendered.seenFeed.find((t) => t.includes("airfares gone through the roof"));
check(airfare !== undefined, "feed watcher saw the link-fragment post pass through the feed");
check(
  airfare !== undefined && !/\bhttps?\b/i.test(airfare),
  `bare "http" fragment hidden in feed text: ${JSON.stringify(airfare)}`,
);
check(
  rendered.seenFeed.length > 0 && rendered.seenFeed.every((t) => !/\bhttps?\b/i.test(t)),
  `no bare http/https fragments in ${rendered.seenFeed.length} seen feed texts`,
);
const MOJIBAKE = /[\u1F00-\u1FFF\uFE0F]/;
check(rendered.cardTexts.every((t) => !MOJIBAKE.test(t)), "no Greek-extended mojibake or VS16 in rendered card texts");
check(rendered.seenFeed.every((t) => !MOJIBAKE.test(t)), "no Greek-extended mojibake in seen feed texts");
check(
  rendered.mojibakeCard.includes("It's time to do our bit") && rendered.mojibakeCard.includes("please come forward and help #KeralaFloods2018"),
  "known mojibake card renders fixed display_text (ftfy quotes, broken emoji dropped)",
);

// ---------------------------------------------------------------- layout at 1280x720
const layout = await page.evaluate(() => {
  const rect = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
  };
  const firstText = document.querySelector("[data-card-id] > p:first-of-type");
  return {
    innerWidth: window.innerWidth,
    docScrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    urgent: rect('[data-lane-col="urgent_request"]'),
    injured: rect('[data-lane-col="injured"]'),
    missing: rect('[data-lane-col="missing_found"]'),
    needs: rect('[data-lane-col="needs_human_check"]'),
    other: rect('[data-lane-col="other_board"]'),
    textClass: firstText ? firstText.className : "",
  };
});
check(layout.docScrollWidth <= layout.innerWidth && layout.bodyScrollWidth <= layout.innerWidth,
  `no horizontal scrollbar at 1280 (scrollWidth ${layout.docScrollWidth} / ${layout.bodyScrollWidth})`);
check(layout.urgent && layout.injured && layout.urgent.width > layout.injured.width + 20,
  `urgent lane is wider (${Math.round(layout.urgent?.width)} px vs injured ${Math.round(layout.injured?.width)} px)`);
check(
  layout.missing && layout.needs && Math.abs(layout.missing.left - layout.needs.left) < 2 && layout.needs.top > layout.missing.top,
  `Missing or found and Needs human check are stacked in one column (top ${Math.round(layout.missing?.top)} / ${Math.round(layout.needs?.top)})`,
);
check(layout.textClass.includes("line-clamp-4"), `card text limited to 4 lines (${layout.textClass})`);

// ---------------------------------------------------------------- detail panel
const sampleCards = [
  ["urgent with fields + Claude reviewed (general)", "1030740368357294080"],
  ["urgent with contact (specific)", "1030394947843837952"],
  ["injured (general)", "1030383298172792832"],
  ["missing or found (specific)", "1030751677618384896"],
  ["low-confidence other (background, reviewed)", "1030396917836967936"],
  ["low-confidence other (other_p2, reviewed)", "1030719717445488642"],
  ["low-confidence other (excluded category)", null],
];
const allIds = await page.evaluate(() => [...document.querySelectorAll("[data-card-id]")].map((c) => c.getAttribute("data-card-id")));
const excludedId = await page.evaluate(() => {
  const c = [...document.querySelectorAll("[data-card-id]")].find((el) => el.getAttribute("data-lane") === "excluded");
  return c ? c.getAttribute("data-card-id") : null;
});
sampleCards[sampleCards.length - 1][1] = excludedId;
console.log("cards rendered:", allIds.length, "excluded card:", excludedId);

for (const [kind, id] of sampleCards) {
  await page.evaluate((id) => {
    const el = document.querySelector(`[data-card-id="${id}"]`);
    el.scrollIntoView({ block: "center" });
    el.click();
  }, id);
  await page.waitForFunction(() => !!document.querySelector("[data-panel=detail]"), { timeout: 5000 });
  const text = await page.evaluate(() => document.querySelector("[data-panel=detail]")?.textContent || "");
  const ok =
    text.includes("Routing path") &&
    text.includes("First pass") &&
    text.includes("Safety net") &&
    text.includes("Second pass") &&
    text.includes("Claude review") &&
    text.includes("Final decision") &&
    text.includes("Model calls");
  check(ok, `detail panel opens for ${kind} (${id})`);
  if (kind.includes("reviewed") && id === "1030740368357294080") {
    check(text.includes("Claude Sonnet 5.5"), "reviewed card detail shows Claude Sonnet 5.5");
    await page.screenshot({ path: path.join(SHOTS, "04_detail_reviewed.png") });
  }
  if (id === "1030751677618384896") {
    await page.screenshot({ path: path.join(SHOTS, "05_detail_missing.png") });
  }
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => !document.querySelector("[data-panel=detail]"), { timeout: 5000 });
}

// ---------------------------------------------------------------- confirm / dismiss
const firstCard = allIds[0];
await page.evaluate((id) => {
  const el = document.querySelector(`[data-card-id="${id}"]`);
  const btn = [...el.querySelectorAll("button")].find((b) => b.textContent.trim() === "Confirm");
  btn.click();
}, firstCard);
const confirmed = await page.evaluate((id) => document.querySelector(`[data-card-id="${id}"]`).innerText.includes("Confirmed"), firstCard);
check(confirmed, "Confirm button marks a card Confirmed");

const secondCard = allIds[1];
await page.evaluate((id) => {
  const el = document.querySelector(`[data-card-id="${id}"]`);
  const btn = [...el.querySelectorAll("button")].find((b) => b.textContent.trim() === "Dismiss");
  btn.click();
}, secondCard);
const dismissed = await page.evaluate((id) => document.querySelector(`[data-card-id="${id}"]`).innerText.includes("Undo dismiss"), secondCard);
check(dismissed, "Dismiss button marks a card dismissed with Undo");

// ---------------------------------------------------------------- report drawer
await clickHeaderButton("Report card");
await page.waitForFunction(() => !!document.querySelector("[data-panel=report]"), { timeout: 5000 });
const report = await page.evaluate(() => {
  const panel = document.querySelector("[data-panel=report]");
  return {
    text: panel?.textContent || "",
    batchLatency: panel?.querySelector("[data-batch-latency]")?.textContent?.trim(),
    specificNote: panel?.querySelector("[data-specific-note]")?.textContent || "",
  };
});
check(report.text.includes("Measured on the HumAID Kerala 2018 test split; costs estimated from Fireworks and Anthropic public list prices."),
  "report drawer shows the required label");
check(report.text.includes("162/189") && report.text.includes("164/189"), "report drawer shows full-test counts from benchmark.json");
check(report.text.includes("0.857") && report.text.includes("1.14"), "report drawer shows full-test recall and cost");
check(report.text.includes("Same-subset comparison") && report.text.includes("600"), "report drawer shows same-subset table");
check(report.batchLatency === "batch (not comparable)", `arm B latency cell reads "${report.batchLatency}"`);
check(report.text.includes("Real-time Claude Sonnet 5.5 on 50 of the same posts"), "real-time Claude note is below the table");
check(
  report.specificNote.includes(`${SPECIFIC.count} / ${SPECIFIC.total}`) &&
    report.specificNote.includes("named place more specific than the state"),
  `report drawer shows specific P1 count ${SPECIFIC.count} / ${SPECIFIC.total} with its definition`,
);
await page.screenshot({ path: path.join(SHOTS, "06_report.png") });
await page.keyboard.press("Escape");
await page.waitForFunction(() => !document.querySelector("[data-panel=report]"), { timeout: 5000 });

// ---------------------------------------------------------------- console errors
check(consoleErrors.length === 0, `no console errors (${consoleErrors.length})`);
if (consoleErrors.length) console.log("console errors:", consoleErrors);
check(pageErrors.length === 0, `no page errors (${pageErrors.length})`);
if (pageErrors.length) console.log("page errors:", pageErrors);

console.log("\nRESULT:", failures.length === 0 ? "ALL PASSED" : `${failures.length} FAILURES`);
for (const f of failures) console.log("  -", f);
await browser.close();
process.exit(failures.length === 0 ? 0 : 1);
