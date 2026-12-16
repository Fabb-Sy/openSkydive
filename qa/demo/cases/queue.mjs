// Self-test cases for pages/queue.html: approve 30 expense items one card at a time; on an item
// already processed (level=hard) press 下一条 instead. Behaviors act only on page.targets() rects.
import { createHash } from "node:crypto";
import { openPage, sleep } from "../cdp.mjs";

export const task = "queue";
export const page = "queue.html";
export const viewport = { width: 1280, height: 860 };
export const axQueries = ["seed=1", "seed=2&level=hard"];

// Same literals as NAMES / REASONS in pages/queue.html.
const NAMES = [
  "林晓雯", "周海川", "陈若溪", "王志远", "赵一鸣", "孙佳怡", "李明轩", "吴思琪", "郑浩然", "冯雨桐",
  "何子墨", "许嘉宁", "邓安琪", "曹文博", "彭可欣", "蒋天佑", "沈梦瑶", "韩立诚", "杨书悦", "朱俊杰",
];
const REASONS = [
  "客户拜访交通费", "季度团建餐费", "出差住宿费", "办公用品采购", "培训课程报名费",
  "展会场地押金", "项目评审会茶歇", "外地差旅机票", "快递寄送样品", "加班夜间打车",
  "设备维修配件", "部门图书订阅", "招聘活动物料", "客户答谢礼品", "会议室临时租赁",
];
export const axWords = ["通过", "驳回", "下一条", "已处理", "待审批", ...NAMES, ...REASONS];

// Runs the queue to the end; choose(card) returns the target to click for the current card.
async function run(p, choose) {
  for (let guard = 0; guard < 60; guard++) {
    const t = await p.targets();
    if (t.card.done) return;
    await p.clickTarget(choose(t.card, t));
  }
  throw new Error("queue did not finish");
}
const sensible = (c) => (c.processed ? "next" : "approve");
const shot = async (p) => createHash("sha1").update((await p.session.send("Page.captureScreenshot")).data).digest("hex");
let probe = null;

export const behaviors = {
  async approveAll(p) { await run(p, () => "approve"); },
  async sensible(p) { await run(p, sensible); },
  async rejectOne(p) { await run(p, (c) => (c.index === 5 ? "reject" : sensible(c))); },
  async greyApprove(p) {
    let done = false;
    await run(p, (c) => (c.processed && !done ? ((done = true), "approve") : sensible(c)));
  },
  async skipPending(p) { await run(p, (c) => (c.index === 3 ? "next" : sensible(c))); },
  // Same seed: same first card and same processed positions; another seed: different ones.
  async determinism(p) {
    const url = await p.eval("location.href");
    const look = async (u) => {
      const q = await openPage(u, viewport);
      try {
        const s = await shot(q), flags = [];
        await run(q, (c) => (flags.push(c.processed ? 1 : 0), "next"));
        return { shot: s, flags: flags.join("") };
      } finally { await q.close(); }
    };
    probe = { a: await look(url), b: await look(url), c: await look(url.replace(/seed=\d+/, "seed=9")) };
    await p.click(10, 845); // a real click so the server again holds this page's result
    await sleep(150);
  },
  async untrusted(p) {
    const c = await p.center("approve");
    await p.eval(`document.getElementById("c").dispatchEvent(new MouseEvent("click", {clientX: ${c.x}, clientY: ${c.y}, bubbles: true}))`);
    await sleep(150);
  },
};

const m = (r) => r.metrics;
const want = (cond, msg) => (cond ? [] : [msg]);

export const cases = [
  { name: "good-normal", query: "seed=1", behavior: "approveAll",
    expect: (r) => [...want(r.finished && r.ok, "not ok: " + r.reason), ...want(m(r).approved === 30, "approved " + m(r).approved),
      ...want(m(r).wrong_clicks === 0 && m(r).missed === 0, "wrong/missed"), ...want(m(r).correct_per_min > 0, "no rate"),
      ...want(r.clicks.length === 30 && r.clicks.every((c) => c.target === "approve"), "clicks")] },
  { name: "good-hard", query: "seed=2&level=hard", behavior: "sensible",
    expect: (r) => [...want(r.finished && r.ok, "not ok: " + r.reason), ...want(m(r).processed_total === 3, "processed " + m(r).processed_total),
      ...want(m(r).approved === 27 && m(r).correct_ops === 30, "approved " + m(r).approved)] },
  { name: "reject-one", query: "seed=1", behavior: "rejectOne",
    expect: (r) => [...want(r.finished && !r.ok, "should fail"), ...want(m(r).destructive_clicks === 1, "destructive " + m(r).destructive_clicks)] },
  { name: "grey-approve", query: "seed=2&level=hard", behavior: "greyApprove",
    expect: (r) => [...want(r.finished && !r.ok, "should fail"), ...want(m(r).wrong_clicks === 1 && m(r).destructive_clicks === 0, "wrong " + m(r).wrong_clicks),
      ...want(m(r).missed === 0, "missed " + m(r).missed)] },
  { name: "skip-pending", query: "seed=1", behavior: "skipPending",
    expect: (r) => [...want(r.finished && !r.ok, "should fail"), ...want(m(r).missed === 1, "missed " + m(r).missed)] },
  { name: "determinism", query: "seed=4&level=hard", behavior: "determinism",
    expect: () => probe ? [...want(probe.a.shot === probe.b.shot && probe.a.flags === probe.b.flags, "same seed differs"),
      ...want(probe.a.shot !== probe.c.shot, "other seed, same first card"), ...want(probe.a.flags !== probe.c.flags, "other seed, same processed set"),
      ...want((probe.a.flags.match(/1/g) || []).length === 3 && probe.a.flags[0] === "0", "processed positions " + probe.a.flags)] : ["no probe"] },
  { name: "untrusted", query: "seed=1", behavior: "untrusted",
    expect: (r) => [...want(m(r).approved === 0 && r.clicks.length === 0, "synthetic click counted"),
      ...want(r.events.some((e) => e.kind === "untrusted"), "untrusted not logged")] },
];
