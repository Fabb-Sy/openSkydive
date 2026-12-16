#!/usr/bin/env python3
"""Summarize one demo results directory into a side-by-side table.

  python3 qa/demo/summarize_demo.py RESULTS_DIR

Reads runs.jsonl (run_demo.py) and proxy.jsonl (qa/live/rec_proxy.py; absent for fake runs) and
writes summary.json and summary.md. Per run, cloud model calls are the proxy lines whose start
falls inside the run; for the export items, calls while waiting are those before the page's ready
time. The local model's work is not a cloud call and is not counted. Medians and worst values use
warm, valid runs (all valid runs if no warm one); success rate is over all valid runs. Nothing is
left out: the controls and the local model's weak cases get their own sections.
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

ROLES = {"demo": "演示任务", "weak": "快模型弱项场景", "control": "对照（不该有差别）"}


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 2) if xs else None


def worst(xs, high=True):
    xs = [x for x in xs if x is not None]
    return (max(xs) if high else min(xs)) if xs else None


def fmt(x, unit=""):
    if x is None:
        return "–"
    if isinstance(x, float) and unit == " ratio":
        return f"{round(x * 100)}%"
    if isinstance(x, float):
        x = round(x, 1) if abs(x) >= 10 else round(x, 2)
    return f"{x}{unit}"


def with_calls(runs, calls):
    for r in runs:
        if r.get("start") is None:
            r["calls"] = None
            continue
        inside = [c for c in calls if r["start"] - 0.05 <= c["start"] <= r["end"] + 0.05]
        r["calls"] = len(inside)
        ready = ((r.get("page") or {}).get("metrics") or {}).get("ready_at")
        r["calls_waiting"] = len([c for c in inside if ready and c["start"] <= ready / 1000]) if ready else None
        if not calls and r["agent"].startswith("fake"):
            r["calls"], r["calls_waiting"] = 0, (0 if ready else None)
    return runs


def item_kind(item: str) -> str:
    return item.split("-")[0]


def extra(kind, rs):
    """The item's own measures over the runs rs (page metrics)."""
    m = [((r.get("page") or {}).get("metrics") or {}) for r in rs]
    if kind == "export":
        return {"latency_ms_median": med([x.get("latency_ms") for x in m]),
                "latency_ms_worst": worst([x.get("latency_ms") for x in m]),
                "calls_waiting_median": med([r.get("calls_waiting") for r in rs]),
                "false_triggers": sum((x.get("false_triggers") or 0) + (x.get("distractor_clicks") or 0) for x in m)}
    if kind == "whiteboard":
        errs = [c.get("err_px") for r in rs for c in ((r.get("page") or {}).get("clicks") or [])]
        return {"done_ratio": med([x["step_ok"] / x["steps_total"] for x in m if x.get("steps_total")]),
                "err_px_median": med(errs), "err_px_max": worst(errs),
                "wrong_neighbour": sum(x.get("wrong_neighbour") or 0 for x in m)}
    if kind == "inbox":
        return {"done_ratio": med([x["correct_ops"] / x["unread_total"] for x in m if x.get("unread_total")]),
                # per minute of the run's own time, so a run cut off at its time limit still counts its work
                "correct_per_min_median": med([round(x.get("correct_ops", 0) / (r["wall_s"] / 60), 2)
                                               for x, r in zip(m, rs) if r.get("wall_s")]),
                "correct_per_min_worst": worst([round(x.get("correct_ops", 0) / (r["wall_s"] / 60), 2) for x, r in zip(m, rs) if r.get("wall_s")],
                        high=False),
                "wrong_clicks": sum(x.get("wrong_clicks") or 0 for x in m),
                "missed": sum(x.get("missed") or 0 for x in m),
                "destructive_clicks": sum(x.get("destructive_clicks") or 0 for x in m)}
    return {}


EXTRA_COLS = {
    "export": [("latency_ms_median", "就绪→点击 中位", "ms"), ("latency_ms_worst", "最差", "ms"),
               ("calls_waiting_median", "等待期调用", ""), ("false_triggers", "误触发", "")],
    "whiteboard": [("done_ratio", "完成比例", "ratio"), ("err_px_median", "定位误差中位", "px"), ("err_px_max", "最大", "px"),
                   ("wrong_neighbour", "点错相邻", "")],
    "inbox": [("done_ratio", "完成比例", "ratio"), ("correct_per_min_median", "正确操作/分 中位", ""), ("correct_per_min_worst", "最差", ""),
              ("wrong_clicks", "误点", ""), ("missed", "漏点", ""), ("destructive_clicks", "破坏性", "")],
}
# The narration for each task, for whoever presents the report. Kept here, never on the pages.
NARRATION = {
    "export": "大模型每看一眼要两秒多，还要花钱；它不知道什么时候完成，只能隔一会儿看一次，所以完成后往往还要再等一个来回才点下去。",
    "whiteboard": "这个白板是一整块画布，读不到按钮，大模型只能看截图猜坐标；每点一下都要再截图确认，小图标还容易点到隔壁。",
    "inbox": "列表是画出来的，读不到哪条未读；大模型每勾一条都要重新截图看一眼，四十条就是几十个来回。",
}


def summarize(out: Path) -> dict:
    runs = [json.loads(l) for l in open(out / "runs.jsonl") if l.strip()]
    proxy = out / "proxy.jsonl"
    calls = [json.loads(l) for l in open(proxy) if l.strip()] if proxy.exists() else []
    runs = with_calls(runs, calls)
    groups = defaultdict(list)
    for r in runs:
        groups[(r["item"], r["agent"])].append(r)
    configs = []
    for (item, agent), rs in groups.items():
        skipped = [r for r in rs if r.get("skipped")]
        valid = [r for r in rs if r.get("valid") and not r.get("skipped")]
        warm = [r for r in valid if not r.get("cold")] or valid
        c = {"item": item, "agent": agent, "role": rs[0].get("role"), "planned": len(rs), "valid": len(valid),
             "skipped": skipped[0]["skipped"] if skipped else None,
             "ok": sum(1 for r in valid if r.get("ok")),
             "success_rate": round(sum(1 for r in valid if r.get("ok")) / len(valid), 2) if valid else None,
             "wall_s_median": med([r.get("wall_s") for r in warm]), "wall_s_worst": worst([r.get("wall_s") for r in warm]),
             "calls_median": med([r.get("calls") for r in warm]), "asked_total": sum(r.get("asked") or 0 for r in valid),
             "asked_median": med([r.get("asked") for r in warm]),
             "cold_ok": next((r.get("ok") for r in valid if r.get("cold")), None),
             "ax_clean": [((r.get("ax_check") or {}).get("ok")) for r in valid],
             "failures": [{"run": r["run"], "seed": r.get("seed"), "ending": r.get("ending"),
                           "reason": (r.get("page") or {}).get("reason")} for r in valid if not r.get("ok")]}
        c.update(extra(item_kind(item), warm))
        configs.append(c)
    order = {a: i for i, a in enumerate(dict.fromkeys(r["agent"] for r in runs))}
    items = list(dict.fromkeys(r["item"] for r in runs))
    configs.sort(key=lambda c: (items.index(c["item"]), order[c["agent"]]))
    summary = {"dir": str(out), "runs": len(runs), "configs": configs,
               "meta": json.loads((out / "meta.json").read_text()) if (out / "meta.json").exists() else {}}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    (out / "summary.md").write_text(markdown(summary, items))
    return summary


def markdown(s, items) -> str:
    meta = s["meta"]
    lines = [f"# 演示对比：{', '.join(meta.get('agents', []))}", "",
             f"提交 `{(meta.get('commit') or '')[:9]}`{'（有未提交改动）' if meta.get('dirty') else ''}，"
             f"模型 {meta.get('model') or '无（假 agent）'}，种子 {meta.get('seeds')}，每项 1 冷 + {meta.get('runs')} 热。"
             "成功率按有效轮；耗时、调用、专有指标按热的有效轮（只有冷启动一轮时就用它）（中位 / 最差）。"
             "模型调用只算云端大模型，本地模型不算。超时的轮照实记为失败，完成比例说明做到了哪一步。", ""]
    if meta.get("informal"):
        lines[0:0] = [f"> **{meta['informal']}**", ""]
    for log in sorted(Path(s["dir"]).glob("*.bridge.stderr.log")):
        text = log.read_text(errors="replace")
        if "locate is not offered" in text:  # the bridge's own words when the local model could not be offered
            line = next(l for l in text.splitlines() if "locate is not offered" in l)
            lines += [f"**注意：{log.name} 里桥接报告本地定位没有上线**：`{line.strip()[:200]}`。这一档的结果不代表本地模型。", ""]
    src = {a: v for a, v in (meta.get("bridge_src") or {}).items() if v}
    if src:
        base = meta.get("bridge_base") or {}
        lines += ["各配置的桥接代码：" + "；".join(f"{a} = {v.get('ref')} @ `{(v.get('commit') or '')[:9]}`"
                                            + (f"（{base[a]}）" if a in base else "") for a, v in src.items()), ""]
    by_item = defaultdict(list)
    for c in s["configs"]:
        by_item[c["item"]].append(c)
    for role in ("demo", "weak", "control"):
        its = [i for i in items if by_item[i] and by_item[i][0].get("role") == role]
        if not its:
            continue
        lines += [f"## {ROLES[role]}", ""]
        for item in its:
            cols = EXTRA_COLS.get(item_kind(item), [])
            head = ["配置", "有效/计划", "成功率", "耗时中位", "最差", "模型调用中位", "提问（合计）"] + [h for _, h, _ in cols]
            lines += [f"### {item}", ""]
            if item_kind(item) in NARRATION:
                lines += [f"> 解说：{NARRATION[item_kind(item)]}", ""]
            lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
            for c in by_item[item]:
                if c["skipped"]:
                    lines.append(f"| {c['agent']} | 跳过：{c['skipped']} |" + " |" * (len(head) - 2))
                    continue
                row = [c["agent"], f"{c['valid']}/{c['planned']}",
                       "–" if c["success_rate"] is None else f"{round(c['success_rate'] * 100)}%",
                       fmt(c["wall_s_median"], " s"), fmt(c["wall_s_worst"], " s"), fmt(c["calls_median"]),
                       fmt(c["asked_total"])] + [fmt(c.get(k), u and " " + u) for k, _, u in cols]
                lines.append("| " + " | ".join(row) + " |")
            fails = [(c["agent"], f) for c in by_item[item] for f in c["failures"]]
            if fails:
                lines += ["", "失败的轮：" + "；".join(f"{a} 第 {f['run']} 轮（种子 {f['seed']}，结束 {f['ending']}）：{f['reason']}"
                                                for a, f in fails)]
            lines.append("")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    s = summarize(Path(sys.argv[1]))
    print((Path(sys.argv[1]) / "summary.md").read_text())
