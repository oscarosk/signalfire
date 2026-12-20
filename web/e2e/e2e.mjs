// End-to-end browser test of the SignalFire demo (headless, 1280x720).
//
// Start the demo server first (python scripts/demo.py), then:
//   BROWSER_PATH="/path/to/chrome-or-edge" npm run e2e
// BROWSER_PATH is a Chrome/Chromium/Edge executable; if unset, common install
// locations are tried. DEMO_URL overrides http://127.0.0.1:8000.
//
// It runs the full cached replay three times, checks the on-screen counters
// against results/benchmark.json (including the faint "full run:" lines), the
// Specific-first lanes with the "General appeals and reports (n)" divider
// (expanded by default, collapsible), the Human labels toggle with plain
// language labels and urgency-based agreement chips (teal "urgent ✓",
// outlined grey when the human label is not urgent, neutral grey for
// disagreements between urgent labels; no amber chips), the "Truly urgent
// caught" counter, hidden http
// fragments and mojibake, the 1280x720 layout, the detail panel for every card
// kind, Confirm/Dismiss, the report drawer (including the specific-vs-board
// urgency comparison computed from the replay) and console/page errors.
// Screenshots go to web/e2e/shots (git-ignored).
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

// Expected values derived from the replay data (not hard-coded on screen).
const replay = fs
  .readFileSync(path.join(ROOT, "results", "replay.jsonl"), "utf8")
  .split("\n")
  .filter((l) => l.trim())
  .map((l) => JSON.parse(l));
const STATE_WORDS = new Set(["kerala", "india", "state", "south", "southern"]);
function isSpecific(final) {
  const words = (final.place || "")
    .toLowerCase()
    .replace(/[^a-z\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  const placeOk = words.some((w) => !STATE_WORDS.has(w));
  const detail = !!final.need || final.people_count != null || !!final.contact;
  return placeOk && detail;
}
const P1 = new Set(["requests_or_urgent_needs", "missing_or_found_people", "injured_or_dead_people"]);
function agreementOf(r) {
  const humanP1 = r.true_priority === "P1";
  const pred = r.final.category;
  const predP1 = P1.has(pred);
  if (!humanP1) return "not_urgent";
  if (predP1 && pred === r.true_label) return "urgent_agree";
  if (predP1) return "category_mismatch";
  return "missed_urgent";
}
const boardCards = replay.filter((r) => r.route === "board");
const expectedBuckets = { urgent_agree: 0, category_mismatch: 0, missed_urgent: 0, not_urgent: 0 };
for (const r of boardCards) expectedBuckets[agreementOf(r)] += 1;
const specificCards = boardCards.filter((r) => isSpecific(r.final));
const expectedSpecific = {
  total: specificCards.length,
  urgent: specificCards.filter((r) => r.true_priority === "P1").length,
  boardTotal: boardCards.length,
  boardUrgent: boardCards.filter((r) => r.true_priority === "P1").length,
};

const browser = await puppeteer.launch({
  executablePath: browserPath(),
  headless: true,
  args: ["--no-sandbox", "--disable-gpu", "--window-size=1280,720"],
});
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 720, deviceScaleFactor: 1 });

const consoleErrors = [];
const pageErrors = [];
// The Try a post warm-up GET only has a handler on the Vercel deployment; on
// local servers /api/try is 404 and the browser logs a failed-resource error.
const tryHosted = /^\.vercel\.app$/i.test(new URL(BASE).hostname);
page.on("console", (m) => {
  if (m.type() !== "error") return;
  const loc = m.location()?.url || "";
  if (!tryHosted && loc.includes("/api/try")) return;
  consoleErrors.push(m.text());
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

// Static deployment (keyless, no server): detected by the attribution footer.
const isStatic = await page.evaluate(() => !!document.querySelector("[data-static-footer]"));
console.log(`target: ${BASE} (${isStatic ? "static" : "server"} mode)`);
if (isStatic) {
  const footer = await page.evaluate(
    () => document.querySelector("[data-static-footer]")?.textContent?.replace(/\s+/g, " ").trim() || "",
  );
  const expectedFooter =
    "Posts from HumAID (Alam et al., 2021), CC BY-NC-SA 4.0. Non-commercial research demo. Replay of recorded model outputs; no model is called on this page.";
  check(footer === expectedFooter, `static footer attribution text is present and exact`);
  const headerButtons = await page.evaluate(() =>
    [...document.querySelectorAll("header button")].map((b) => (b.textContent || "").trim()),
  );
  check(
    !headerButtons.includes("Live") && !headerButtons.includes("Cached"),
    `Live/Cached mode switch is hidden in static mode (header buttons: ${JSON.stringify(headerButtons)})`,
  );
  const badge = await page.evaluate(() => document.querySelector("[data-mode-badge]")?.textContent?.trim());
  check(badge === "Static replay", `static mode badge reads "${badge}"`);
}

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

// ---------------------------------------------------------------- specific first, general expanded by default
const expandedState = await page.evaluate(() => {
  const cards = [...document.querySelectorAll("[data-card-id]")];
  const toggles = [...document.querySelectorAll("[data-general-toggle]")];
  const orderOk = toggles.every((t) => {
    const section = t.closest("[data-general-section]");
    let prev = section.previousElementSibling;
    while (prev) {
      if (prev.matches("[data-card-id]") && prev.getAttribute("data-specific") !== "true") return false;
      prev = prev.previousElementSibling;
    }
    // every card inside the general section is non-specific
    const inside = [...section.querySelectorAll("[data-card-id]")];
    return inside.every((c) => c.getAttribute("data-specific") === "false");
  });
  const counts = toggles.map((t) => {
    const m = (t.textContent || "").match(/General appeals and reports \((\d+)\)/);
    return m ? Number(m[1]) : -1;
  });
  return {
    total: cards.length,
    specific: cards.filter((c) => c.getAttribute("data-specific") === "true").length,
    general: cards.filter((c) => c.getAttribute("data-specific") === "false").length,
    toggleCount: toggles.length,
    toggleGeneral: counts.reduce((a, b) => a + b, 0),
    allExpanded: toggles.every((t) => t.getAttribute("aria-expanded") === "true"),
    titles: toggles.map((t) => t.textContent.trim()),
    orderOk,
  };
});
check(
  expandedState.total === SPECIFIC.cards_total && expandedState.specific === SPECIFIC.cards_specific,
  `general sections expanded by default: ${expandedState.total} cards rendered (${expandedState.specific} specific + ${expandedState.general} general)`,
);
check(expandedState.toggleCount > 0 && expandedState.allExpanded, `all ${expandedState.toggleCount} "General appeals and reports (n)" dividers are expanded by default`);
check(expandedState.toggleGeneral === SPECIFIC.cards_total - SPECIFIC.cards_specific,
  `divider counts sum to ${expandedState.toggleGeneral} general cards == ${SPECIFIC.cards_total - SPECIFIC.cards_specific}`);
check(expandedState.titles.every((t) => /General appeals and reports \(\d+\)/.test(t)), `divider labels: ${JSON.stringify(expandedState.titles)}`);
check(expandedState.orderOk, "specific cards come first, then the divider, then only general cards");
await page.screenshot({ path: path.join(SHOTS, "07_general_expanded.png") });

// collapse one lane and re-expand
const urgentToggle = expandedState.titles.length ? "urgent_request" : null;
const urgentGeneral = await page.evaluate(() => {
  const section = document.querySelector('[data-general-section="urgent_request"]');
  return section ? section.querySelectorAll("[data-card-id]").length : 0;
});
await page.evaluate(() => document.querySelector('[data-general-toggle="urgent_request"]').click());
await new Promise((r) => setTimeout(r, 200));
const afterCollapse = await page.evaluate(() => ({
  total: document.querySelectorAll("[data-card-id]").length,
  expanded: document.querySelector('[data-general-toggle="urgent_request"]').getAttribute("aria-expanded"),
}));
check(
  afterCollapse.expanded === "false" && afterCollapse.total === SPECIFIC.cards_total - urgentGeneral,
  `collapsing the urgent divider hides its ${urgentGeneral} general cards (${afterCollapse.total} rendered)`,
);
await page.screenshot({ path: path.join(SHOTS, "08_general_collapsed.png") });
await page.evaluate(() => document.querySelector('[data-general-toggle="urgent_request"]').click());
await new Promise((r) => setTimeout(r, 200));
const afterReexpand = await page.evaluate(() => document.querySelectorAll("[data-card-id]").length);
check(afterReexpand === SPECIFIC.cards_total, `re-expanding restores all ${afterReexpand} cards`);

// ---------------------------------------------------------------- human labels
const labels = await page.evaluate(() => {
  const chips = [...document.querySelectorAll("[data-human-label]")].map((el) => ({
    text: el.textContent || "",
    agreement: el.getAttribute("data-agreement"),
    className: el.className,
  }));
  const by = {};
  for (const c of chips) by[c.agreement] = (by[c.agreement] || 0) + 1;
  return {
    total: chips.length,
    by,
    sample: {
      agree: chips.find((c) => c.agreement === "urgent_agree"),
      notUrgent: chips.find((c) => c.agreement === "not_urgent"),
      mismatch: chips.find((c) => c.agreement === "category_mismatch"),
      missed: chips.find((c) => c.agreement === "missed_urgent"),
    },
    anyUnderscore: chips.some((c) => c.text.includes("_")),
    noAmberChips: chips.every((c) => !c.className.includes("amber")),
    notUrgentGreyOutline: chips
      .filter((c) => c.agreement === "not_urgent")
      .every((c) => c.className.includes("border-stone") && c.className.includes("bg-white")),
    agreeTeal: chips.filter((c) => c.agreement === "urgent_agree").every((c) => c.className.includes("teal") && c.text.endsWith("urgent ✓")),
    disagreeGrey: chips
      .filter((c) => c.agreement === "category_mismatch" || c.agreement === "missed_urgent")
      .every((c) => c.className.includes("stone")),
  };
});
for (const key of ["urgent_agree", "category_mismatch", "missed_urgent", "not_urgent"]) {
  check(
    labels.by[key] === expectedBuckets[key],
    `human-label bucket ${key}: ${labels.by[key] ?? 0} == ${expectedBuckets[key]} (from replay)`,
  );
}
check(labels.total === SPECIFIC.cards_total, `human-label chips on all ${labels.total} cards`);
check(!labels.anyUnderscore, "human-label chips use plain-language labels (no underscores)");
check(labels.noAmberChips, "no human-label chip uses amber (amber is the urgent colour)");
check(labels.notUrgentGreyOutline, '"not urgent" human-label chip is outlined grey');
check(labels.agreeTeal, 'teal "urgent ✓" chips when both human label and pipeline are P1 and agree');
check(labels.disagreeGrey, "category mismatches / missed urgent between urgent labels are neutral grey");
console.log("sample chips:", JSON.stringify(labels.sample));
check(
  labels.sample.agree?.text.startsWith("Human label: ") && labels.sample.agree.text.endsWith("· urgent ✓"),
  `agree chip sample: "${labels.sample.agree?.text}"`,
);
check(
  labels.sample.notUrgent?.text.endsWith("· not urgent"),
  `not-urgent chip sample: "${labels.sample.notUrgent?.text}"`,
);
check(
  labels.sample.mismatch?.text.includes("urgent ✓ (pipeline: "),
  `two-P1 category mismatch chip sample: "${labels.sample.mismatch?.text}"`,
);
await clickHeaderButton("Human labels"); // turn back off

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
  const ts = await page.evaluate(
    () => document.querySelector("[data-panel=detail] p.text-stone-500")?.textContent || "",
  );
  check(
    /Aug 2018/.test(ts) && ts.includes("IST"),
    `detail panel timestamp has date and timezone (${JSON.stringify(ts.trim())})`,
  );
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
const report = await page.evaluate(async () => {
  const panel = document.querySelector("[data-panel=report]");
  const isStatic = !!document.querySelector("[data-static-footer]");
  let specificStats;
  let routing;
  if (isStatic) {
    const get = (name) => new URL(`data/${name}`, location.href).href;
    specificStats = await (await fetch(get("specific_stats.json"))).json();
    routing = await (await fetch(get("routing.json"))).json();
  } else {
    const summary = await (await fetch("/api/summary")).json();
    specificStats = summary.specific_stats;
    routing = summary.routing;
  }
  const sections = [...panel.querySelectorAll("section")];
  const sameSection = sections.find((sec) => sec.textContent.includes("Same-subset comparison"));
  const sameHeaders = sameSection ? [...sameSection.querySelectorAll("thead th")] : [];
  const refHeight = sameHeaders.length ? sameHeaders[0].getBoundingClientRect().height : 0;
  return {
    text: panel?.textContent || "",
    batchLatency: panel?.querySelector("[data-batch-latency]")?.textContent?.trim(),
    specificNote: panel?.querySelector("[data-specific-note]")?.textContent || "",
    specificCompare: panel?.querySelector("[data-specific-compare]")?.textContent || "",
    routingText: panel?.querySelector("[data-routing-section]")?.textContent || "",
    routingTotal: panel?.querySelector("[data-routing-total]")?.textContent || "",
    idaiText: panel?.querySelector("[data-idai-section]")?.textContent || "",
    idaiNote: panel?.querySelector("[data-idai-note]")?.textContent?.replace(/\s+/g, " ").trim() || "",
    speedText: panel?.querySelector("[data-speed-section]")?.textContent || "",
    speedNote: panel?.querySelector("[data-speed-note]")?.textContent?.replace(/\s+/g, " ").trim() || "",
    speedRuns: panel?.querySelector("[data-speed-runs]")?.textContent?.replace(/\s+/g, " ").trim() || "",
    sameHeaderWrapped: sameHeaders.filter((th) => th.getBoundingClientRect().height > refHeight + 2).length,
    sameHeaderCount: sameHeaders.length,
    specificStats,
    routing,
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
const pct = (x) => Math.round(x * 100);
const expectedCompare = `Specific cards were truly urgent ${expectedSpecific.urgent} of ${expectedSpecific.total} times (${pct(expectedSpecific.urgent / expectedSpecific.total)}%) vs ${expectedSpecific.boardUrgent} of ${expectedSpecific.boardTotal} (${pct(expectedSpecific.boardUrgent / expectedSpecific.boardTotal)}%) across the board.`;
check(
  report.specificCompare.replace(/\s+/g, " ").trim() === expectedCompare,
  `report drawer comparison "${report.specificCompare.replace(/\s+/g, " ").trim()}" == "${expectedCompare}"`,
);
check(
  report.specificStats &&
    report.specificStats.specific_urgent === expectedSpecific.urgent &&
    report.specificStats.specific_total === expectedSpecific.total &&
    report.specificStats.board_urgent === expectedSpecific.boardUrgent &&
    report.specificStats.board_total === expectedSpecific.boardTotal,
  "/api/summary specific_stats are computed from the replay data and match the replay-derived counts",
);
// Cyclone Idai and Ultra-fast speed blocks (from generalization.json / speed.json)
const localGen = JSON.parse(fs.readFileSync(path.join(ROOT, "results", "generalization.json"), "utf8"));
const localSpeed = JSON.parse(fs.readFileSync(path.join(ROOT, "results", "speed.json"), "utf8"));
const genA = localGen.arms.A;
const genC = localGen.arms.C;
check(
  report.idaiText.includes("Cyclone Idai 2019") &&
    report.idaiText.includes(`${genA.p1_on_board}/${genA.p1_true}`) &&
    report.idaiText.includes(`${genC.tp}/${genC.p1_true}`),
  "report drawer shows the Cyclone Idai generalization block",
);
check(
  report.idaiNote.includes("matched SignalFire's P1 recall") &&
    report.idaiNote.includes(`$${genC.est_cost_per_1k_usd.toFixed(2)}`) &&
    report.idaiNote.includes(`$${genA.est_cost_per_1k_usd.toFixed(2)}`) &&
    report.idaiNote.includes("added 4 urgent posts"),
  `report drawer shows the honest DeepSeek-alone note: "${report.idaiNote.slice(0, 120)}…"`,
);
check(
  report.speedText.includes("Ultra-fast vs standard DeepSeek") &&
    report.speedText.includes("deepseek-v4p1-flash-1214-ultrafast"),
  "report drawer shows the Ultra-fast vs standard speed block",
);
const speedOk = localSpeed.summary
  ? report.speedNote.includes(`${localSpeed.summary.category_agree}/${localSpeed.summary.both_ok}`) &&
    report.speedNote.includes(`${localSpeed.summary.p1_urgency_agree}/${localSpeed.summary.both_ok}`)
  : report.speedNote.includes(`${localSpeed.agreement.category_agree}/${localSpeed.agreement.both_ok}`);
check(speedOk, `report drawer shows speed agreement: "${report.speedNote}"`);
if (localSpeed.summary) {
  const seeds = localSpeed.summary.seeds || localSpeed.runs.map((r) => r.seed);
  check(
    seeds.every((seed) => report.speedRuns.includes(`seed ${seed}:`)) &&
      report.speedNote.includes(`${localSpeed.summary.runs} runs × ${localSpeed.n_per_run} posts`),
    `report drawer shows all ${seeds.length} speed runs and the range: "${report.speedRuns}"`,
  );
}
check(
  report.sameHeaderCount >= 7 && report.sameHeaderWrapped === 0,
  `same-subset table headers do not wrap (${report.sameHeaderWrapped} of ${report.sameHeaderCount} wrapped)`,
);

// Routing counts: the serving models Nexus Auto picked (first pass vs
// escalation) and the Claude calls, from results/routing.json.
const localRouting = JSON.parse(fs.readFileSync(path.join(ROOT, "results", "routing.json"), "utf8"));
check(
  report.routing &&
    report.routing.first_pass.calls === localRouting.first_pass.calls &&
    report.routing.escalation.calls === localRouting.escalation.calls &&
    report.routing.claude_reviewer.calls === localRouting.claude_reviewer.calls,
  `routing data matches results/routing.json (first ${localRouting.first_pass.calls}, escalation ${localRouting.escalation.calls}, Claude ${localRouting.claude_reviewer.calls})`,
);
check(
  report.routingText.includes("Models Nexus Auto chose") &&
    report.routingText.includes(`deepseek-v4p1-flash-1214-ultrafast × ${localRouting.first_pass.by_model["deepseek-v4p1-flash-1214-ultrafast"].toLocaleString("en-US")}`) &&
    report.routingText.includes(`claude-sonnet-5-5 × ${localRouting.claude_reviewer.calls}`),
  "report drawer shows serving-model routing counts and Claude calls",
);
check(
  report.routingTotal.includes(`${localRouting.total_calls.toLocaleString("en-US")} calls in total`),
  `report drawer shows routing total ${localRouting.total_calls.toLocaleString("en-US")} calls`,
);
await page.screenshot({ path: path.join(SHOTS, "06_report.png") });
await page.keyboard.press("Escape");
await page.waitForFunction(() => !document.querySelector("[data-panel=report]"), { timeout: 5000 });

// ---------------------------------------------------------------- board header title
const titleInfo = await page.evaluate(() => {
  const h1 = document.querySelector("header h1");
  return {
    text: h1?.textContent?.replace(/\s+/g, " ").trim() || "",
    truncated: h1 ? h1.scrollWidth > h1.clientWidth + 1 : true,
  };
});
check(!titleInfo.truncated, `board title is not truncated at 1280 ("${titleInfo.text}")`);
check(titleInfo.text.includes("Kerala floods"), "board title names the event");

// ---------------------------------------------------------------- top-bar links
const navLinks = await page.evaluate(() => ({
  quiz: document.querySelector('[data-nav="you-vs-signalfire"]')?.getAttribute("href") || "",
  tryPost: document.querySelector('[data-nav="try-a-post"]')?.getAttribute("href") || "",
  quizText: document.querySelector('[data-nav="you-vs-signalfire"], [data-nav="you-vs-signalfire"]')?.textContent?.trim(),
  tryText: document.querySelector('[data-nav="try-a-post"]')?.textContent?.trim(),
}));
check(navLinks.quiz.includes("you-vs-signalfire.html"), `board top bar links to You vs SignalFire (${navLinks.quiz})`);
check(navLinks.tryPost.includes("try.html"), `board top bar links to Try a post (${navLinks.tryPost})`);
check(navLinks.quizText === "You vs SignalFire" && navLinks.tryText === "Try a post",
  `top bar link labels: "${navLinks.quizText}", "${navLinks.tryText}"`);

// ---------------------------------------------------------------- You vs SignalFire (static quiz)
const quizUrl = new URL("you-vs-signalfire.html", `${BASE}/`).href;
await page.goto(quizUrl, { waitUntil: "networkidle0" });
await page.waitForSelector("[data-quiz-start]", { timeout: 10000 });
await page.screenshot({ path: path.join(SHOTS, "09_quiz_intro.png") });
await page.click("[data-quiz-start]");
await page.waitForSelector("[data-quiz-post]", { timeout: 10000 });
const quizInfo = await page.evaluate(() => ({
  posts: document.querySelectorAll("[data-quiz-post]").length,
  timer: document.querySelector("[data-quiz-timer]")?.textContent?.trim() || "",
}));
const quizFooter = await page.evaluate(
  () => document.querySelector("[data-quiz-footer]")?.textContent?.replace(/\s+/g, " ").trim() || "",
);
check(
  quizFooter ===
    "Posts from HumAID (Alam et al., 2021), CC BY-NC-SA 4.0. Non-commercial research demo. Replay of recorded model outputs; no model is called on this page.",
  "You vs SignalFire page carries the HumAID attribution footer",
);
const quizData = await page.evaluate(async (staticMode) => {
  const res = await fetch(staticMode ? "./data/quiz.json" : "/api/quiz");
  return res.json();
}, isStatic);
check(quizInfo.posts === 20, `quiz shows 20 posts (${quizInfo.posts})`);
check(/^\d+s left$/.test(quizInfo.timer) && parseInt(quizInfo.timer, 10) <= 60,
  `quiz 60-second timer running ("${quizInfo.timer}")`);
check(quizData.size === 20 && quizData.urgent_true === 5 && quizData.seed === 42,
  `quiz data: ${quizData.size} posts, ${quizData.urgent_true} truly urgent, seed ${quizData.seed}`);
// Mark every post "Not urgent" and submit.
await page.evaluate(() => {
  for (const post of document.querySelectorAll("[data-quiz-post]")) {
    post.querySelector("[data-quiz-not-urgent]").click();
  }
});
await page.waitForFunction(
  () => !document.querySelector("[data-quiz-submit]")?.disabled,
  { timeout: 5000 },
);
await page.click("[data-quiz-submit]");
await page.waitForSelector("[data-quiz-result]", { timeout: 10000 });
const quizResult = await page.evaluate(() => ({
  rows: document.querySelectorAll("[data-quiz-row]").length,
  caught: document.querySelector('[data-quiz-total="caught"]')?.textContent || "",
  flagged: document.querySelector('[data-quiz-total="flagged"]')?.textContent || "",
  time: document.querySelector('[data-quiz-total="time"]')?.textContent || "",
  yourCalls: [...document.querySelectorAll("[data-quiz-your-call]")].map((el) => el.textContent.trim()),
  signals: [...document.querySelectorAll("[data-quiz-signal]")].map((el) => el.textContent.trim()),
  humans: [...document.querySelectorAll("[data-quiz-human]")].map((el) => el.textContent.trim()),
}));
const signalCaught = quizData.posts.filter((p) => p.human_urgent && p.signal.on_board).length;
const signalFlagged = quizData.posts.filter((p) => p.signal.on_board).length;
check(quizResult.rows === 20, `quiz results show all 20 posts (${quizResult.rows})`);
check(
  quizResult.caught.includes("You: 0 / 5") && quizResult.caught.includes(`SignalFire: ${signalCaught} / 5 on the board`),
  `quiz totals (caught): "${quizResult.caught.replace(/\s+/g, " ").trim()}"`,
);
check(
  quizResult.flagged.includes("You: 0 / 20") && quizResult.flagged.includes(`SignalFire: ${signalFlagged} / 20 on the board`),
  `quiz totals (flagged): "${quizResult.flagged.replace(/\s+/g, " ").trim()}"`,
);
check(/You: \d+\.\d s/.test(quizResult.time) && quizResult.time.includes("SignalFire: median"),
  `quiz totals (time): "${quizResult.time.replace(/\s+/g, " ").trim()}"`);
check(
  quizResult.yourCalls.length === 20 && quizResult.yourCalls.every((c) => c === "Not urgent"),
  "quiz result rows show the judge's choices",
);
check(
  quizResult.signals.every((s) => s === "Stored" || s.startsWith("On board · ")) &&
    quizResult.signals.filter((s) => s.startsWith("On board · ")).length === signalFlagged,
  `quiz result rows show SignalFire's recorded decisions (${signalFlagged} on board)`,
);
check(
  quizResult.humans.length === 20 && quizResult.humans.every((h) => / · (urgent|not urgent)$/.test(h)),
  "quiz result rows show the human labels",
);
await page.screenshot({ path: path.join(SHOTS, "09_quiz_result.png"), fullPage: false });

// ---------------------------------------------------------------- Try a post (live serverless function)
const tryUrl = new URL("try.html", `${BASE}/`).href;
const tryRequests = [];
const tryListener = (r) => {
  if (r.url().includes("/api/try")) tryRequests.push(r.method());
};
page.on("request", tryListener);
await page.goto(tryUrl, { waitUntil: "networkidle0" });
await page.waitForSelector("[data-try-input]", { timeout: 10000 });
await new Promise((r) => setTimeout(r, 400));
const tryUi = await page.evaluate(() => ({
  maxLength: document.querySelector("[data-try-input]")?.getAttribute("maxlength"),
  note: document.querySelector("[data-try-note]")?.textContent?.replace(/\s+/g, " ").trim(),
  limits: document.querySelector("[data-try-limits]")?.textContent?.replace(/\s+/g, " ").trim(),
  boardHref: [...document.querySelectorAll("header a")].find((a) => a.textContent.trim() === "Board")?.getAttribute("href"),
}));
check(tryRequests.includes("GET"), `Try a post warms the function with a GET ping on open (${JSON.stringify(tryRequests)})`);
check(
  (tryUi.limits || "").includes("best effort per server instance") && (tryUi.limits || "").includes("capped demo key"),
  `Try a post discloses best-effort per-instance limits and capped demo key: "${tryUi.limits}"`,
);
check(tryUi.maxLength === "400", `Try a post text box is limited to 400 characters (maxlength=${tryUi.maxLength})`);
check(
  tryUi.note === "Your text is sent to Fireworks for classification and not stored.",
  `Try a post shows the privacy note: "${tryUi.note}"`,
);
check((tryUi.boardHref || "").includes("index.html") || tryUi.boardHref === "/",
  `Try a post links back to the board (${tryUi.boardHref})`);
// The serverless function only exists on the Vercel deployment (the local
// static file server and the FastAPI dev server do not serve /api/try).
const tryAvailable = isStatic && /\.vercel\.app$/i.test(new URL(BASE).hostname);
if (tryAvailable) {
  const tryText = "Need drinking water and boats for 12 people stranded in Rasuwa, please call 9847556550";
  await page.type("[data-try-input]", tryText);
  await page.click("[data-try-submit]");
  await page.waitForSelector("[data-try-result], [data-try-error]", { timeout: 60000 });
  const tryResult = await page.evaluate(() => ({
    error: document.querySelector("[data-try-error]")?.textContent?.trim() || null,
    lane: document.querySelector("[data-try-lane]")?.textContent?.trim() || "",
    resultText: document.querySelector("[data-try-result]")?.textContent || "",
    reason: document.querySelector("[data-try-reason]")?.textContent?.trim() || "",
    model: document.querySelector("[data-try-model]")?.textContent?.trim() || "",
    latency: document.querySelector("[data-try-latency]")?.textContent?.trim() || "",
  }));
  check(!tryResult.error, `Try a post returned a classification (error: ${tryResult.error})`);
  check(tryResult.lane === "Urgent request", `Try a post lane: "${tryResult.lane}"`);
  const urgentMentions = (tryResult.resultText.match(/urgent request/gi) || []).length;
  check(urgentMentions === 1, `Try a post does not repeat "urgent request" (${urgentMentions} mention)`);
  check(
    /\d+(\.\d+)? (ms|s)/.test(tryResult.latency) &&
      (parseFloat(tryResult.latency) <= 3 ||
        (await page.$("[data-try-cold]")) !== null ||
        !/s$/.test(tryResult.latency)),
    `Try a post labels calls over 3 s with a server start-up hint (${tryResult.latency})`,
  );
  check(
    tryResult.resultText.includes("Need") && tryResult.resultText.includes("Place") &&
      tryResult.resultText.includes("Contact") && tryResult.resultText.includes("Board (human review)"),
    "Try a post shows extracted fields and routing decision",
  );
  check(tryResult.reason.length > 0, `Try a post shows a reason: "${tryResult.reason}"`);
  check(tryResult.model.length > 0, `Try a post shows the model Auto chose: "${tryResult.model}"`);
  check(/\d+(\.\d+)? (ms|s)/.test(tryResult.latency), `Try a post shows latency: "${tryResult.latency}"`);
  await page.screenshot({ path: path.join(SHOTS, "10_try_result.png") });
} else {
  console.log("SKIP: /api/try not present on this target (static file server without serverless functions)");
}

// ---------------------------------------------------------------- console errors
check(consoleErrors.length === 0, `no console errors (${consoleErrors.length})`);
if (consoleErrors.length) console.log("console errors:", consoleErrors);
check(pageErrors.length === 0, `no page errors (${pageErrors.length})`);
if (pageErrors.length) console.log("page errors:", pageErrors);

console.log("\nRESULT:", failures.length === 0 ? "ALL PASSED" : `${failures.length} FAILURES`);
for (const f of failures) console.log("  -", f);
await browser.close();
process.exit(failures.length === 0 ? 0 : 1);
