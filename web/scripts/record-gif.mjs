// Record a 20-30 s GIF of the board replay from the live static site at
// 1280x720 and convert it with ffmpeg (docs/demo.gif, under 8 MB).
//
//   cd web && node scripts/record-gif.mjs
//   DEMO_URL=<url> node scripts/record-gif.mjs
//
// Frames go to web/e2e/shots/gif-frames (git-ignored); ffmpeg must be on PATH.
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.resolve(HERE, "..");
const ROOT = path.resolve(WEB, "..");
const FRAMES = path.join(WEB, "e2e", "shots", "gif-frames");
const OUT = path.join(ROOT, "docs", "demo.gif");
const URL = process.env.DEMO_URL || "https://signalfire-triage.vercel.app";
const TARGET_SECONDS = 24;
const FRAME_INTERVAL_MS = 400;
const MAX_CAPTURE_MS = 75000;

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
    console.error("No Chrome/Edge executable found; set BROWSER_PATH.");
    process.exit(2);
  }
  return found;
}

fs.rmSync(FRAMES, { recursive: true, force: true });
fs.mkdirSync(FRAMES, { recursive: true });
fs.mkdirSync(path.dirname(OUT), { recursive: true });

const browser = await puppeteer.launch({
  executablePath: browserPath(),
  headless: true,
  args: ["--no-sandbox", "--disable-gpu", "--window-size=1280,720"],
});
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 720, deviceScaleFactor: 1 });
await page.goto(URL, { waitUntil: "networkidle0" });
await page.waitForSelector("header select");

// 4x speed: 1,582 posts at 80 posts/s ~ 20 s, inside the 20-30 s window.
await page.evaluate(() => {
  const sel = document.querySelector("header select");
  const opt = [...sel.options].find((o) => o.textContent.trim() === "4×");
  sel.value = opt.value;
  sel.dispatchEvent(new Event("change", { bubbles: true }));
  const btn = [...document.querySelectorAll("header button")].find((b) =>
    /Start replay/.test(b.textContent || ""),
  );
  btn.click();
});

// Capture PNG frames until the replay finishes (or MAX_CAPTURE_MS), then a
// short hold on the final board. The GIF timeline is then fitted to
// TARGET_SECONDS, so the recording is a time-lapse of the whole replay.
const started = Date.now();
let i = 0;
let done = false;
while (Date.now() - started < MAX_CAPTURE_MS) {
  const file = path.join(FRAMES, `frame_${String(i).padStart(4, "0")}.png`);
  await page.screenshot({ path: file });
  i += 1;
  done = await page.evaluate(() =>
    [...document.querySelectorAll("header button")].some((b) => /Replay again/.test(b.textContent || "")),
  );
  if (done) break;
  await new Promise((r) => setTimeout(r, FRAME_INTERVAL_MS));
}
for (let k = 0; k < 4; k++) {
  await new Promise((r) => setTimeout(r, 200));
  const file = path.join(FRAMES, `frame_${String(i).padStart(4, "0")}.png`);
  await page.screenshot({ path: file });
  i += 1;
}
const frames = i;
const FPS = Math.min(8, Math.max(2, frames / TARGET_SECONDS));
await browser.close();
console.log(`Captured ${frames} frames from ${URL} (replay done: ${done}); GIF at ${FPS.toFixed(2)} fps = ${(frames / FPS).toFixed(1)} s`);

execFileSync(
  "ffmpeg",
  [
    "-y", "-loglevel", "error",
    "-framerate", FPS.toFixed(3),
    "-i", path.join(FRAMES, "frame_%04d.png"),
    "-vf",
    "split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle",
    "-loop", "0",
    OUT,
  ],
  { stdio: "inherit" },
);
const mb = fs.statSync(OUT).size / 1024 / 1024;
console.log(`Wrote ${OUT} (${mb.toFixed(2)} MB)`);
if (mb >= 8) {
  console.error("GIF is over 8 MB; lower FPS or max_colors.");
  process.exit(1);
}
