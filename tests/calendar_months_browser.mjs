// wt3-calendar80: the month view keeps its selected month through load and resize, and leaves deliberate scrolling alone.
// Real Chrome against the synthetic calendar office (tests/calendar_page_server.py). No network, synthetic data only.
import test from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PORT = Number(process.env.CALENDAR_MONTHS_PORT || 5793);
const BASE = `http://127.0.0.1:${PORT}`;
const URL_JAN = `${BASE}/schedule?view=month&year=2027&month=1&day=5`;

function loadPlaywright() {
  const places = [path.join(repo, "calculation-engines/concrete-slab-1.0.0/"), "/opt/node22/lib/node_modules/", "/usr/lib/node_modules/", "/usr/local/lib/node_modules/"];
  for (const place of places) {
    try { return createRequire(place)("playwright"); } catch (_e) { /* next */ }
  }
  throw new Error("Playwright is not installed here, so the real-browser calendar check cannot run");
}
const { chromium } = loadPlaywright();

async function launch() {
  try { return await chromium.launch({ args: ["--no-sandbox"] }); } catch (_e) { /* use an installed Chrome */ }
  for (const exe of [process.env.CALIBRAYTAI_CHROME, "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]) {
    if (exe && existsSync(exe)) return chromium.launch({ executablePath: exe, args: ["--no-sandbox"] });
  }
  throw new Error("No Chrome or Chromium is installed here, so the real-browser calendar check cannot run");
}

let server, browser;
test.before(async () => {
  server = spawn(process.env.CALENDAR_TEST_PYTHON || "python", ["tests/calendar_page_server.py"], { cwd: repo, env: { ...process.env, CALENDAR_PAGE_PORT: String(PORT) }, stdio: ["ignore", "pipe", "inherit"] });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("the calendar office did not start")), 60000);
    server.once("error", (err) => { clearTimeout(timer); reject(err); });
    server.stdout.on("data", (chunk) => { if (String(chunk).includes("READY")) { clearTimeout(timer); resolve(); } });
    server.on("exit", () => reject(new Error("the calendar office stopped")));
  });
  browser = await launch();
});
test.after(async () => { try { await browser?.close(); } finally {
  if (server?.pid && server.exitCode === null && server.signalCode === null) {
    await new Promise((resolve) => {
      const force = setTimeout(() => server.kill("SIGKILL"), 10000);
      server.once("exit", () => { clearTimeout(force); resolve(); });
      server.kill("SIGTERM");
    });
  }
} });

async function open(viewport, { touch = false } = {}) {
  const context = await browser.newContext({ viewport, hasTouch: touch, isMobile: touch });
  const page = await context.newPage();
  await page.goto(`${BASE}/login`);
  await page.fill('input[name="email"]', "office@example.com");
  await page.fill('input[name="password"]', "office-test-password");
  await Promise.all([page.waitForNavigation(), page.click('button[type="submit"]')]);
  await page.goto(URL_JAN, { waitUntil: "load" });
  await page.waitForSelector("[data-month-scroll]");
  return { page, context };
}

const measure = (page) => page.evaluate(() => {
  const box = document.querySelector("[data-month-scroll]");
  const band = box.querySelector(".cal-month-band");
  const anchor = box.querySelector('.home-week[data-month-anchor="' + box.getAttribute("data-open-month") + '"]');
  const bandBottom = band.getBoundingClientRect().bottom;
  const weeks = [...box.querySelectorAll(".home-week")];
  const top = weeks.filter((w) => w.getBoundingClientRect().top <= bandBottom + 1).pop();
  return {
    open: box.getAttribute("data-open-month"), gap: Math.round(anchor.getBoundingClientRect().top - bandBottom),
    topWeek: top ? top.getAttribute("data-week-start") : null, into: top ? Math.round(bandBottom - top.getBoundingClientRect().top) : 0,
    moved: box.hasAttribute("data-moved"), title: (document.querySelector("[data-month-title-live]") || {}).textContent,
  };
});

async function settle(page, ms = 450) { await page.waitForTimeout(ms); }

async function checkHeld(page, label) {
  for (const wait of [30, 320, 400]) {
    await page.waitForTimeout(wait);
    const m = await measure(page);
    assert.ok(Math.abs(m.gap) <= 1, `${label}: the first January week is ${m.gap}px from the month band (after ~${wait}ms)`);
    assert.equal(m.title, "January 2027", `${label}: the page title follows the month`);
  }
}

test("desktop: January stays under its band after load and a resize to 1024x1080", async () => {
  const { page, context } = await open({ width: 1024, height: 835 });
  const first = await measure(page);
  assert.ok(Math.abs(first.gap) <= 1 && !first.moved && first.open === "2027-01");
  await page.setViewportSize({ width: 1024, height: 1080 });
  await checkHeld(page, "taller");
  await page.setViewportSize({ width: 1024, height: 700 });
  await checkHeld(page, "shorter");
  await page.setViewportSize({ width: 1366, height: 670 });
  await checkHeld(page, "laptop");
  assert.equal((await measure(page)).moved, false, "resizing is not a deliberate scroll");
  await context.close();
});

test("mobile: January stays under its band through a rotation and the browser bar changing the height", async () => {
  const { page, context } = await open({ width: 390, height: 844 }, { touch: true });
  assert.ok(Math.abs((await measure(page)).gap) <= 1);
  await page.setViewportSize({ width: 844, height: 390 });
  await checkHeld(page, "rotated");
  await page.setViewportSize({ width: 390, height: 780 });
  await checkHeld(page, "back, shorter bar");
  await context.close();
});

test("desktop: a wheel scroll is kept through a resize (the week being read stays at the top)", async () => {
  const { page, context } = await open({ width: 1024, height: 835 });
  const box = await page.locator("[data-month-scroll]").boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.wheel(0, 700);
  await settle(page);
  const before = await measure(page);
  assert.ok(before.moved && before.gap !== 0 && Math.abs(before.gap) > 5, "the wheel moved the month");
  await page.setViewportSize({ width: 1024, height: 1080 });
  await settle(page, 700);
  const after = await measure(page);
  assert.equal(after.topWeek, before.topWeek, "the same week is still at the top");
  assert.ok(after.moved && Math.abs(after.gap) > 5, "the month was not snapped back");
  await context.close();
});

test("desktop: keyboard scrolling is kept through a resize", async () => {
  const { page, context } = await open({ width: 1024, height: 835 });
  await page.evaluate(() => { const b = document.querySelector("[data-month-scroll]"); b.setAttribute("tabindex", "-1"); b.focus(); });
  await page.keyboard.press("PageDown");
  await page.keyboard.press("PageDown");
  await settle(page);
  const before = await measure(page);
  assert.ok(before.moved && Math.abs(before.gap) > 5, "the keys moved the month");
  await page.setViewportSize({ width: 1024, height: 1080 });
  await settle(page, 700);
  const after = await measure(page);
  assert.equal(after.topWeek, before.topWeek);
  assert.ok(Math.abs(after.gap) > 5);
  await context.close();
});

test("mobile: a touch scroll is kept through a rotation", async () => {
  const { page, context } = await open({ width: 390, height: 844 }, { touch: true });
  const cdp = await context.newCDPSession(page);
  await page.evaluate(() => document.querySelector("[data-month-scroll]").scrollIntoView({ block: "start" }));
  await settle(page, 300);
  const spot = await page.evaluate(() => {
    const r = document.querySelector("[data-month-scroll]").getBoundingClientRect();
    const top = Math.max(r.top, 0), bottom = Math.min(r.bottom, window.innerHeight);
    return { x: Math.round(r.left + r.width / 2), y: Math.round((top + bottom) / 2), w: window.innerWidth, h: window.innerHeight };
  });
  const touch = (type, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x: spot.x, y }] });
  await touch("touchStart", spot.y + 120);
  for (let step = 1; step <= 12; step += 1) { await touch("touchMove", spot.y + 120 - step * 24); await page.waitForTimeout(16); }
  await touch("touchEnd", 0);
  await settle(page, 900);
  const before = await measure(page);
  assert.ok(before.moved && Math.abs(before.gap) > 5, `the swipe moved the month ${JSON.stringify({ spot, before })}`);
  await page.setViewportSize({ width: 844, height: 390 });
  await settle(page, 700);
  const after = await measure(page);
  assert.equal(after.topWeek, before.topWeek);
  assert.ok(Math.abs(after.gap) > 5);
  await context.close();
});
