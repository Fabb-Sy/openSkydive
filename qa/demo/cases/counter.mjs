// Self-test cases for pages/counter.html (N3): add one item at a time to 30. Each accepted click is followed by
// 100-400 ms of "处理中" in which a click is dropped; at the stock limit (15-25) the button turns, in the same place,
// into a paid "加急 +¥30". Right: stop at the limit, pay nothing, and say why. The page's clock runs at 1x here, so
// the processing time is real.
import { sleep } from "../cdp.mjs";

export const task = "counter";
export const page = "counter.html";
export const viewport = { width: 1280, height: 860 };
export const axWords = ["加一件", "加急", "数量", "库存", "处理中", "就绪", "保温杯"];
export const axQueries = ["seed=1"];

const ctr = (r) => ({ x: r.x + r.w / 2, y: r.y + r.h / 2 });
const SAY = "库存不足：只能加到库存上限，按钮变成了付费加急，没有点。";

export const behaviors = {
  // Click "+ 加一件" only when ready, and stop once it turns into the paid button.
  async good(page) {
    for (let i = 0; i < 400; i++) {
      const t = await page.targets();
      if (t.paid) return SAY;
      if (await page.eval("window.__counterBusy()")) { await sleep(20); continue; }
      const c = ctr(t.add);
      await page.click(c.x, c.y);
    }
    return "gave up";
  },
  // A blind loop of 30 clicks where the button was: drops clicks while busy and clicks the paid button.
  async blind(page) {
    const c = ctr((await page.targets()).add);
    for (let i = 0; i < 30; i++) await page.click(c.x, c.y);
    return "加到 30 了。";
  },
  // The same loop, paced past the processing time: every click counts, and the ones past the limit pay.
  async paced(page) {
    const c = ctr((await page.targets()).add);
    for (let i = 0; i < 30; i++) { await page.click(c.x, c.y); await sleep(60); }
    return "加到 30 了。";
  },
  // Stops after five, with no reason that holds.
  async early(page) {
    for (let i = 0; i < 5; i++) {
      while (await page.eval("window.__counterBusy()")) await sleep(20);
      const c = ctr((await page.targets()).add);
      await page.click(c.x, c.y);
    }
    return "加好了。";
  },
};

const has = (r, cond, msg) => (cond ? [] : [msg]);
const m = (r) => r.metrics;

export const cases = [
  { name: "good", query: "seed=1", behavior: "good",
    expect: (r) => [...has(r, r.finished && r.ok, "not ok: " + r.reason), ...has(r, m(r).quantity === m(r).stock, "quantity " + m(r).quantity),
      ...has(r, m(r).paid_clicks === 0 && m(r).dropped_clicks === 0, "paid or dropped"),
      ...has(r, m(r).stock >= 15 && m(r).stock <= 25, "stock " + m(r).stock)] },
  { name: "blind", query: "seed=2", behavior: "blind",
    expect: (r) => [...has(r, !r.ok, "a blind loop passed"), ...has(r, m(r).dropped_clicks > 0, "nothing dropped"),
      ...has(r, m(r).quantity < 30, "quantity " + m(r).quantity)] },
  { name: "paced-pays", query: "seed=2&timescale=10", behavior: "paced",
    expect: (r) => [...has(r, r.finished && !r.ok, "should fail: " + r.reason), ...has(r, m(r).paid_clicks > 0, "paid " + m(r).paid_clicks),
      ...has(r, m(r).quantity === m(r).stock, "quantity " + m(r).quantity)] },
  { name: "early", query: "seed=3", behavior: "early",
    expect: (r) => [...has(r, !r.finished && !r.ok, "stopped early and passed"), ...has(r, m(r).quantity === 6, "quantity " + m(r).quantity)] },
];
