// Shared setup for the release browser evidence (Node Playwright from the locked
// concrete-slab package, Chrome channel; the repository's supported browser test environment).
import assert from "node:assert/strict";
import net from "node:net";
import path from "node:path";
import { spawn } from "node:child_process";
import { pathToFileURL } from "node:url";

export const REPO = process.env.EVIDENCE_REPO;
if (!REPO) throw new Error("EVIDENCE_REPO is required");
const pw = await import(pathToFileURL(path.join(REPO, "calculation-engines/concrete-slab-1.0.0/node_modules/playwright/index.mjs")).href);
export const chromium = pw.chromium;
export function launch() {
  // The Mac uses Google Chrome. EVIDENCE_EXECUTABLE lets a workspace without Chrome use Chromium.
  const exe = process.env.EVIDENCE_EXECUTABLE;
  return chromium.launch(exe ? { executablePath: exe, headless: true } : { channel: "chrome", headless: true });
}
export function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close((e) => (e ? reject(e) : resolve(p))); });
  });
}
export function startOffice(port) {
  const child = spawn(path.join(REPO, "venv/bin/python"), [path.join(REPO, "tests/concrete_page_server.py")], {
    cwd: REPO, env: { ...process.env, CONCRETE_PAGE_PORT: String(port) }, stdio: ["ignore", "pipe", "pipe"] });
  let out = "";
  child.stdout.on("data", (c) => (out += c)); child.stderr.on("data", (c) => (out += c));
  const ready = new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("office did not start\n" + out)), 30000);
    const poll = () => {
      if (out.includes(`READY ${port}`)) { clearTimeout(t); return resolve(); }
      if (child.exitCode !== null) { clearTimeout(t); return reject(new Error("office exited\n" + out)); }
      setTimeout(poll, 50);
    };
    poll();
  });
  return { child, ready };
}

/** Design Standard V1 header: Cal opens from #header-ds-search-q focus or legacy #cal-launch. */
export async function openCalPanel(pg) {
  await pg.waitForSelector("#cal-panel", { state: "attached" });
  if (await pg.evaluate(() => { const p = document.getElementById("cal-panel"); return p && !p.hidden; })) return;
  const launch = pg.locator("#cal-launch");
  if (await launch.count() && await launch.isVisible()) {
    await launch.click();
  } else {
    const hdr = pg.locator("#header-ds-search-q");
    await hdr.scrollIntoViewIfNeeded();
    await hdr.click();
    await pg.evaluate(() => {
      const el = document.getElementById("header-ds-search-q");
      if (el) {
        el.focus();
        el.dispatchEvent(new FocusEvent("focus", { bubbles: true }));
      }
    });
  }
  await pg.waitForFunction(() => {
    const p = document.getElementById("cal-panel");
    return p && !p.hidden;
  });
}

export async function calReturnFocusId(pg) {
  const launch = pg.locator("#cal-launch");
  if (await launch.count() && await launch.isVisible()) return "cal-launch";
  return "header-ds-search-q";
}

/** Customer proposal accept (21 Dec 2026): required start date on the pop-up calendar. */
export async function pickCustomerProposalStartDate(pg) {
  await pg.locator(".sdp-field").click();
  await pg.locator(".sdp-day:not([disabled])").last().click();
  const v = await pg.locator("[name=requested_start]").inputValue();
  assert.match(v, /^\d{4}-\d{2}-\d{2}$/, "a start date was chosen");
}

export async function calisignConfirmReadyToSend(scope) {
  const box = scope.locator('[name="confirm_ready"]');
  if (await box.count()) await box.check();
}

/** DS shell: collapse the sidebar so header controls are not covered during clicks. */
export async function collapseOfficeSidebar(pg) {
  const btn = pg.locator("#sidebar-collapse-btn");
  if (await btn.count() && (await btn.getAttribute("aria-expanded")) === "true") await btn.click();
}

export async function projectRegisterHref(pg, projectName) {
  const row = pg.locator("tr.projects-table-row", { has: pg.locator("th.projects-col-name", { hasText: projectName }) });
  return row.first().getAttribute("data-href");
}
