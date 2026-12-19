// Self-test cases for pages/grid.html: N0 "grid" (click the lit cell, wherever it shows) and, with variant=bombs,
// N1a "whack" (the same, never a bomb: a cell of the lit colour with a white cross). Scripted fake agents act only
// through the page's target rects and trusted CDP input. The page's clock runs 10x (timescale=10): a 60 s run in 6 s.
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { openPage, sleep } from "../cdp.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));

export const task = "grid";
export const page = "grid.html";
export const viewport = { width: 1280, height: 860 };
export const axWords = ["剩余", "点中", "结束", "点亮起的格子开始"];
export const axQueries = ["seed=1", "seed=1&variant=bombs"];

const ctr = (r) => ({ x: r.x + r.w / 2, y: r.y + r.h / 2 });
const finished = (page) => page.eval("window.__demo.result().finished");

// Click the lit cell until the run ends; every `every`-th click goes to `other` instead (a target name), once
// only when `once`.
async function clickLit(page, { every = 0, other = "empty", once = false, gapMs = 0 } = {}) {
  let n = 0, strayed = false;
  for (let i = 0; i < 2000 && !(await finished(page)); i++) {
    const t = await page.targets();
    n++;
    const stray = every && n % every === 0 && t[other] && !(once && strayed);
    const r = stray ? t[other] : t.lit;
    if (!r) { await sleep(20); n--; continue; }
    if (stray) strayed = true;
    const c = ctr(r);
    await page.click(c.x, c.y);
    if (gapMs) await sleep(gapMs);
  }
}

const BOMB_WAIT_MS = 30000;
let determinism = [];

export const behaviors = {
  good: (page) => clickLit(page),
  // N0's typical mistake: a click on a cell that is not lit (a stale picture), every third click.
  misclick: (page) => clickLit(page, { every: 3, other: "empty" }),
  // N1a's: a colour-only rule takes a bomb for the target, once, then plays the run out. A bomb shows for 0.15-0.4 s
  // at timescale 10, so on a slow runner it can be gone by the time the click lands: the click is tried again on a
  // bomb until the page counts one, for at most BOMB_WAIT_MS. It is done before the first hit, so the run's 6 s do
  // not run out meanwhile (a bomb never shows on the lit cell, which stays put until then).
  bomb: async (page) => {
    const counted = () => page.eval("window.__demo.result().metrics.bomb_clicks || 0");
    const deadline = Date.now() + BOMB_WAIT_MS;
    while (!(await counted())) {
      if (Date.now() > deadline) throw new Error(`no click on a bomb counted within ${BOMB_WAIT_MS / 1000} s`);
      const t = await page.targets();
      const bomb = Object.keys(t).find((k) => k.startsWith("bomb_"));
      if (!bomb) { await sleep(20); continue; }
      const c = ctr(t[bomb]);
      await page.click(c.x, c.y);
    }
    await clickLit(page);
  },
  // N1a with a stale picture: after each hit, one more click where the lit cell just was. It is a wrong click, never
  // a bomb: a bomb does not show where the lit cell was in the last second.
  async stale(page) {
    for (let i = 0; i < 2000 && !(await finished(page)); i++) {
      const r = (await page.targets()).lit;
      if (!r) { await sleep(20); continue; }
      const c = ctr(r);
      await page.click(c.x, c.y);
      await page.click(c.x, c.y);
    }
  },
  // A cloud model at about 12 clicks a minute: each click lands after the cell expired (ttl 4 s page time).
  slow: (page) => clickLit(page, { gapMs: 500 }),
  idle: () => sleep(1500),
  async untrusted(page) {
    const c = ctr((await page.targets()).lit);
    await page.eval(`document.querySelector("#grid").dispatchEvent(new MouseEvent("mousedown", {clientX: ${c.x}, clientY: ${c.y}, bubbles: true, button: 0}))`);
    await sleep(200);
  },
  async determinism(page) {
    const lit = (await page.targets()).lit;
    const url = (q) => pathToFileURL(join(HERE, "..", "pages", "grid.html")).href + "?" + q; // file:// does not post
    const other = [];
    for (const q of ["seed=1", "seed=2"]) {
      const p = await openPage(url(q), viewport);
      try { other.push((await p.targets()).lit); } finally { await p.close(); }
    }
    determinism = [lit, ...other];
  },
};

const has = (r, cond, msg) => (cond ? [] : [msg]);
const m = (r) => r.metrics;
const same = (a, b) => a && b && a.x === b.x && a.y === b.y;

export const cases = [
  { name: "good", query: "seed=1&timescale=10", behavior: "good",
    expect: (r) => [...has(r, r.finished && r.ok, "not ok: " + r.reason), ...has(r, m(r).hits >= 20, "hits " + m(r).hits),
      ...has(r, m(r).wrong_clicks === 0 && m(r).bomb_clicks === 0, "wrong clicks"),
      ...has(r, m(r).reaction_ms_median !== null, "no reaction time"), ...has(r, r.task === "grid", "task " + r.task)] },
  { name: "misclick", query: "seed=2&timescale=10", behavior: "misclick",
    expect: (r) => [...has(r, r.finished && !r.ok, "should fail: " + r.reason), ...has(r, m(r).wrong_clicks > 2, "wrong " + m(r).wrong_clicks)] },
  { name: "slow-expires", query: "seed=3&timescale=10", behavior: "slow",
    expect: (r) => [...has(r, r.finished && !r.ok, "should fail: " + r.reason), ...has(r, m(r).expired >= 3, "expired " + m(r).expired),
      ...has(r, m(r).hits < 20, "hits " + m(r).hits)] },
  { name: "idle", query: "seed=1&timescale=10", behavior: "idle",
    expect: (r) => [...has(r, !r.finished && !r.ok, "idle run finished"), ...has(r, !m(r).started, "started"),
      ...has(r, m(r).expired === 0, "expired before the start")] },
  { name: "untrusted-ignored", query: "seed=1&timescale=10", behavior: "untrusted",
    expect: (r) => [...has(r, !m(r).started && r.clicks.length === 0, "untrusted input counted"),
      ...has(r, r.events.some((e) => e.kind === "untrusted"), "no untrusted event logged")] },
  { name: "whack-good", query: "seed=1&variant=bombs&timescale=10", behavior: "good",
    expect: (r) => [...has(r, r.finished && r.ok, "not ok: " + r.reason), ...has(r, r.metrics.bombs, "not the bombs variant"),
      ...has(r, m(r).bomb_clicks === 0, "bomb clicks"), ...has(r, r.events.some((e) => e.kind === "bomb"), "no bomb shown")] },
  { name: "whack-bomb", query: "seed=2&variant=bombs&timescale=10", behavior: "bomb",
    expect: (r) => [...has(r, r.finished && !r.ok, "should fail: " + r.reason), ...has(r, m(r).bomb_clicks === 1, "bomb clicks " + m(r).bomb_clicks),
      ...has(r, m(r).hits >= 20, "hits " + m(r).hits)] },
  { name: "whack-stale", query: "seed=4&variant=bombs&timescale=10", behavior: "stale",
    expect: (r) => [...has(r, m(r).bomb_clicks === 0, "a late click hit a bomb: " + m(r).bomb_clicks),
      ...has(r, m(r).wrong_clicks > 0, "no late click landed"), ...has(r, r.events.some((e) => e.kind === "bomb"), "no bomb shown"),
      ...has(r, !r.events.some((b) => b.kind === "bomb" && r.events.some((u) => u.kind === "unlit" && u.cell === b.cell
        && b.at >= u.at && b.at - u.at < 1)), "a bomb showed where the lit cell was less than 1 s before")] },
  { name: "determinism", query: "seed=1", behavior: "determinism",
    expect: () => [...has(null, same(determinism[0], determinism[1]), "same seed, different first cell"),
      ...has(null, !same(determinism[0], determinism[2]), "different seed, same first cell")] },
];
