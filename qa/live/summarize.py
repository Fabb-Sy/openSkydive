#!/usr/bin/env python3
"""Summarize one live QA results directory.

  python3 qa/live/summarize.py RESULTS_DIR [--qally ~/Projects/qally]

Writes RESULTS_DIR/summary.json, RESULTS_DIR/summary.md and one QAlly run record (qally.run/1) per run under
RESULTS_DIR/qally-runs/. With --qally (or QALLY_HOME) the records are schema-checked by QAlly's own checker.

Per calc/form run, model calls are the recording proxy's lines whose start falls inside the run;
model_s = sum of their durations; local_s = wall_s - model_s (observing, local model, clicking, waiting for
the screen, bridge overhead). Medians use warm, valid runs only.
"""
import argparse, hashlib, json, os, statistics as st, sys, time
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import verdict  # noqa: E402
from collections import defaultdict
from pathlib import Path


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 2) if xs else None


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else None


def click_runs(out):
    rows = []
    for log in sorted((out / "click").glob("qa-click-r*.log")):
        label = log.stem
        res = sorted((out / "click").glob(f"*_{label}.json"))
        run = sorted((out / "click").glob(f"*_{label}.run.json"))
        r = {"label": label, "run": int(label.split("-r")[1].split("-")[0]), "seed": int(label.rsplit("-s", 1)[1]),
             "log": str(log.relative_to(out))}
        if run:
            rj = json.loads(run[0].read_text())
            r["stop"] = (rj.get("stop") or {}).get("reason")
            r["run_json"] = str(run[0].relative_to(out))
        if res:
            pj = json.loads(res[0].read_text())  # the page's own result: the oracle
            r.update(correct=pj.get("correct"), misses=pj.get("misses"), clicks_per_min=pj.get("clicks_per_min"),
                     accuracy_pct=pj.get("accuracy_pct"), reaction_mean_ms=(pj.get("reaction_ms") or {}).get("mean"),
                     reaction_median_ms=(pj.get("reaction_ms") or {}).get("median"),
                     rejected_untrusted=pj.get("rejected_untrusted"), result_json=str(res[0].relative_to(out)))
        r["cold"] = r["run"] == 0
        r["valid"] = r.get("stop") not in ("user_input", "esc", "escape")
        r["ok"] = r.get("stop") == "page_finished" and bool(r.get("correct"))
        rows.append(r)
    return rows


def task_runs(out):
    path = out / "tasks" / "runs.jsonl"
    if not path.exists():
        return []
    proxy = out / "proxy.jsonl"
    calls = [json.loads(l) for l in open(proxy) if l.strip()] if proxy.exists() else []
    rows = []
    for l in open(path):
        r = json.loads(l)
        # an environment-invalid run sent no task: no call is its, whatever its time
        cs = [] if r.get("env_invalid") else [c for c in calls if r["start"] - 0.05 <= c["start"] <= r["end"] + 0.05]
        u = lambda c, k: (c.get("usage") or {}).get(k) or 0
        model_s = sum(c["ms"] for c in cs) / 1000
        r.update(calls=len(cs), call_ms=[c["ms"] for c in cs], model_s=round(model_s, 2),
                 local_s=round(r["wall_s"] - model_s, 2),
                 out_tok=sum(u(c, "output_tokens") or u(c, "completion_tokens") for c in cs),
                 in_tok=sum(u(c, "input_tokens") or u(c, "prompt_tokens") for c in cs),
                 cache_read_tok=sum(u(c, "cache_read_input_tokens") for c in cs),
                 cache_write_tok=sum(u(c, "cache_creation_input_tokens") for c in cs),
                 call_errors=sorted({c["status"] for c in cs if c["status"] >= 400}))
        rows.append(r)
    return rows


def qally_record(r, kind, meta, out):
    """One QAlly run record (qally.run/1) for one run; evidence paths relative to the results directory."""
    ev = []
    if kind == "click":
        for i, key in enumerate(("result_json", "run_json", "log")):
            if r.get(key):
                ev.append({"id": f"e{i}", "path": r[key], "kind": key, "sha256": sha(out / r[key])})
        actual = f"{r.get('clicks_per_min')} hits/min, mean reaction {r.get('reaction_mean_ms')} ms, accuracy {r.get('accuracy_pct')} %, stop={r.get('stop')}"
        journey, run_id = "click-benchmark", r["label"]
    else:
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(r["start"]))
        base = f"tasks/{stamp}_{r['label']}_r{r['run']}"
        for i, suf in enumerate((".events.jsonl", ".calc-before.txt", ".calc-after.txt")):
            if (out / f"{base}{suf}").exists():
                ev.append({"id": f"e{i}", "path": base + suf, "kind": suf.strip("."), "sha256": sha(out / f"{base}{suf}")})
        actual = json.dumps(r["oracle"].get("state")) if r["task"] == "form" else f"Calculator tree shows 84: {r['oracle'].get('shows_84')}"
        actual += f"; agent ending={r['ending']}; wall {r['wall_s']} s; {r['calls']} model calls"
        journey, run_id = f"{r['task']}-task", f"{r['label']}-r{r['run']}"
    status = "passed" if r["ok"] else "failed"
    if not r["valid"]:
        status = "blocked"
    crit = {"id": "C01", "status": status, "actual": actual, "evidence": [e["id"] for e in ev]}
    if status == "failed":
        crit["failure_kind"] = "untriaged"
    pf = meta["preflight"]
    return {"schema": "qally.run/1", "run_id": run_id, "attempt": r["run"] + 1, "journey": journey,
            "candidate": {"commit": pf["repo"]["commit"], "dirty": pf["repo"]["dirty"],
                          "build": "bridge/.venv editable install of this commit (and agent/ where present)"},
            "mode": "live", "surface": "macos-desktop", "started": iso(r.get("start")), "ended": iso(r.get("end")),
            "readiness": "ready" if r["valid"] else "not_ready", "criteria": [crit], "evidence": ev,
            "usage": {"requests": r.get("calls", 0), "cost": None, "source": "qa/live/rec_proxy.py proxy.jsonl"},
            "cleanup": "Calculator quit / Chrome --app window and form page server closed after each run",
            "notes": ("cold run" if r.get("cold") else "warm run") + (f"; invalid: {r.get('paused') or r.get('stop')}" if not r["valid"] else "")}


def click_config(clicks, engine):
    """The summary config of the click benchmark. "cold" has the shape the verdict reads for every task."""
    w = [r for r in clicks if not r["cold"] and r["valid"]]
    return {"config": f"click / fast-agent local path / {engine}",
            "key": "click/fast", "task": "click", "agent": "fast",
            "cold_ok": [r["ok"] for r in clicks if r["cold"]],
            "cold": [{"ok": r["ok"], "valid": r["valid"]} for r in clicks if r["cold"]], "warm_valid": len(w),
            "warm_ok": sum(r["ok"] for r in w), "invalid": [r["label"] for r in clicks if not r["valid"]],
            "clicks_per_min_med": med([r.get("clicks_per_min") for r in w]),
            "reaction_mean_ms_med": med([r.get("reaction_mean_ms") for r in w]),
            "accuracy_pct_med": med([r.get("accuracy_pct") for r in w]),
            "warm": [{k: r.get(k) for k in ("seed", "clicks_per_min", "reaction_mean_ms", "accuracy_pct", "stop")} for r in w],
            "cloud_calls": 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--baseline", default=str(Path(__file__).resolve().parent / "baseline.json"))
    ap.add_argument("--write-baseline", action="store_true",
                    help="after judging, store this run's configs into the baseline (replacing the same keys)")
    ap.add_argument("--qally", default=os.environ.get("QALLY_HOME", str(Path.home() / "Projects/qally")))
    a = ap.parse_args()
    out = Path(a.out)
    meta = json.loads((out / "meta.json").read_text())
    clicks, tasks = click_runs(out), task_runs(out)

    summary = {"commit": meta["preflight"]["repo"]["commit"], "dirty": meta["preflight"]["repo"]["dirty"],
               "model": meta["model"], "engine": meta["engine"], "configs": []}
    if clicks:
        summary["configs"].append(click_config(clicks, meta["engine"]))
    g = defaultdict(list)
    for r in tasks:
        g[r["label"]].append(r)
    for label, rs in g.items():
        cold = [r for r in rs if r["cold"]]
        w = [r for r in rs if not r["cold"] and r["valid"]]
        summary["configs"].append({
            "config": f"{label} / {meta['model']}", "key": "{1}/{0}".format(*label.rsplit("-", 1)),
            "agent": label.rsplit("-", 1)[0], "task": label.rsplit("-", 1)[1], "cold": [{k: r[k] for k in ("ok", "wall_s", "calls", "valid")} for r in cold],
            "warm_valid": len(w), "warm_ok": sum(r["ok"] for r in w),
            "invalid": [f"r{r['run']}: {r.get('void') or r.get('paused') or 'reset failed'}" for r in rs if not r["valid"]],
            "wall_s_med": med([r["wall_s"] for r in w]), "calls_med": med([r["calls"] for r in w]),
            "model_s_med": med([r["model_s"] for r in w]), "local_s_med": med([r["local_s"] for r in w]),
            "call_ms_med": med([x for r in w for x in r["call_ms"]]), "out_tok_med": med([r["out_tok"] for r in w]),
            "cache_read_tok_med": med([r.get("cache_read_tok") for r in w]),
            "confirm": rs[0].get("confirm", "off"), "asked": [r.get("asked", 0) for r in rs],
            "agent_said_done_but_failed": sum(1 for r in rs if r["agent_claimed_done"] and not r["ok"] and r["valid"]),
            "warm": [{k: r.get(k) for k in ("run", "ok", "wall_s", "calls", "call_ms", "model_s", "local_s", "ending",
                                             "in_tok", "cache_read_tok", "cache_write_tok", "asked", "questions")} for r in w],
            "failures": [{"run": r["run"], "ending": r["ending"], "end_event": r["end_event"], "oracle": r["oracle"]}
                         for r in rs if r["valid"] and not r["ok"]]})
    base_path = Path(a.baseline)
    baseline = verdict.load_baseline(base_path) or {"configs": {}}
    v = verdict.judge(summary, baseline, meta["warm"], planned=meta.get("planned", ()), exits=meta.get("exits"))
    summary["verdict"] = v
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))

    lines = verdict.verdict_lines(v) + ["", f"# live QA summary", "", f"commit `{summary['commit'][:7]}` dirty={summary['dirty']} model `{meta['model']}` "
             f"engine `{meta['engine']}` warm runs per config {meta['warm']}", "",
             "| config | cold ok | warm ok / valid | warm median | cloud calls (med) | model s / local s (med) | invalid | asked per run |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for c in summary["configs"]:
        if c["config"].startswith("click"):
            lines.append(f"| {c['config']} | {c['cold_ok']} | {c['warm_ok']}/{c['warm_valid']} | {c['clicks_per_min_med']} hits/min, "
                         f"{c['reaction_mean_ms_med']} ms mean reaction, {c['accuracy_pct_med']} % | 0 | - | {len(c['invalid'])} | - |")
        else:
            cold = c["cold"][0] if c["cold"] else {}
            lines.append(f"| {c['config']} | {cold.get('ok')} ({cold.get('wall_s')} s) | {c['warm_ok']}/{c['warm_valid']} | "
                         f"{c['wall_s_med']} s | {c['calls_med']} (call {c['call_ms_med']} ms) | {c['model_s_med']} / {c['local_s_med']} | {len(c['invalid'])} | "
                         f"{c['asked']} ({c['confirm']}) |")
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))

    qd = out / "qally-runs"; qd.mkdir(exist_ok=True)
    recs = [(f"{r['label']}.json", qally_record(r, "click", meta, out)) for r in clicks] + \
           [(f"{r['label']}-r{r['run']}.json", qally_record(r, "task", meta, out)) for r in tasks]
    for name, rec in recs:
        (qd / name).write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    script = Path(a.qally) / "skills/qally/scripts/qally.py"
    if script.exists():  # schema-check with QAlly's own checker (read-only use of that repository)
        sys.path.insert(0, str(script.parent))
        import qally
        rep = qally.Report()
        schema = qally.load_schema("run")
        for name, rec in recs:
            qally.check_schema(rec, schema, schema, name, rep)
        print(f"qally run-record schema check: {len(recs)} records, {len(rep.errors)} errors", *rep.errors[:5], sep="\n")

    print(f"verdict: {v['overall']} (exit {v['exit_code']})")
    if a.write_baseline:
        if summary["dirty"]:
            print("not writing the baseline: agent/ or bridge/ had uncommitted changes in this run", file=sys.stderr)
            return 2
        b = verdict.write_baseline(base_path, [(str(out), summary)])
        print(f"baseline {base_path}: {', '.join(sorted(b['configs']))}")
    return v["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
