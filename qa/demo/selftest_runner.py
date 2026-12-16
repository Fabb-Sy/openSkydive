#!/usr/bin/env python3
"""Offline self-test of run_demo.py and summarize_demo.py: no desktop, no model, no key read.

  python3 qa/demo/selftest_runner.py

1. Unit checks: judge(), model calls counted per run and while waiting, the summary's numbers.
2. The configuration switches (agent_env): what each agent value sets, with a placeholder key.
3. End to end: run_demo.py with the scripted agents `fake` (does each task right) and
   `fake:sloppy` (one typical mistake each) on every demo item; the table must say 100% and 0%,
   every run record must carry the page's result, and the controls are reported as skipped.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "live"))

import run_demo  # noqa: E402
import summarize_demo  # noqa: E402

failures = []


def check(cond, name, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}{': ' + detail if detail else ''}")
    if not cond:
        failures.append(name)


def unit():
    spec = run_demo.ITEMS["export"]
    check(run_demo.judge(spec, "done", {"finished": True, "ok": True}, True, None) == (True, True), "judge: done and page ok")
    check(run_demo.judge(spec, "failed", {"finished": True, "ok": True}, True, None)[0] is False,
          "judge: page ok but the agent failed is a failure")
    check(run_demo.judge(run_demo.ITEMS["export-fail"], "failed", {"finished": True, "ok": True}, True, None)[0],
          "judge: export-fail accepts the agent ending failed (it was told to report the failure)")
    check(run_demo.judge(spec, "done", {"finished": True, "ok": True}, True, "user input")[1] is False,
          "judge: a paused run is invalid")
    check(run_demo.judge(spec, "done", {"finished": False, "ok": False}, True, None)[0] is False,
          "judge: page not finished is a failure")

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        base = dict(item="export", agent="default", role="demo", valid=True, asked=1, seed=1)
        runs = [dict(base, run=0, cold=True, start=100.0, end=130.0, wall_s=30.0, ok=True,
                     page={"metrics": {"ready_at": 120_000, "latency_ms": 2500, "false_triggers": 0}}),
                dict(base, run=1, cold=False, start=200.0, end=226.0, wall_s=26.0, ok=True,
                     page={"metrics": {"ready_at": 220_000, "latency_ms": 2000, "false_triggers": 0}}),
                dict(base, run=2, cold=False, start=300.0, end=340.0, wall_s=40.0, ok=False,
                     page={"metrics": {"ready_at": 330_000, "latency_ms": 4000, "false_triggers": 1}, "reason": "x"})]
        calls = [{"start": t} for t in (101, 110, 125, 201, 205, 210, 223, 301, 335, 500)]
        (out / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs))
        (out / "proxy.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
        s = summarize_demo.summarize(out)
        c = s["configs"][0]
        check(c["success_rate"] == round(2 / 3, 2), "summary: success rate over valid runs", str(c["success_rate"]))
        check(c["wall_s_median"] == 33.0 and c["wall_s_worst"] == 40.0, "summary: time median and worst over warm runs",
              f"{c['wall_s_median']} / {c['wall_s_worst']}")
        check(c["calls_median"] == 3.0, "summary: model calls inside each run (call at t=500 outside)", str(c["calls_median"]))
        check(c["calls_waiting_median"] == 2.0, "summary: calls before the page's ready time", str(c["calls_waiting_median"]))
        check(c["latency_ms_median"] == 3000 and c["latency_ms_worst"] == 4000, "summary: latency median and worst")
        check(c["false_triggers"] == 1 and c["asked_total"] == 3, "summary: false triggers and questions counted")
        md = (out / "summary.md").read_text()
        check("| default | 3/3 | 67% |" in md and "失败的轮" in md, "summary.md: row and failures listed")


def merged():
    """Two sessions merged into one table; the calc control run in both is the calibration anchor."""
    with tempfile.TemporaryDirectory() as d:
        d1, d2, out = Path(d) / "s1", Path(d) / "s2", Path(d) / "m"
        for i, (dd, started, agents, ms) in enumerate(((d1, "20261216T200000Z", ["default@pre18"], 2000),
                                                       (d2, "20261220T200000Z", ["default@pre18", "jiuwen"], 3000))):
            dd.mkdir()
            meta = {"started": started, "agents": agents, "provider": run_demo.PROVIDER,
                    "bridge_src": {a: {"ref": "2fcaf06" if "pre18" in a else "023e926", "commit": "abc" if "pre18" in a else "def"}
                                   for a in agents},
                    "models": {a: {"model": "claude-sonnet-5-5", "bridge_default": "openrouter anthropic/claude-haiku-5.5"}
                               for a in agents}}
            (dd / "meta.json").write_text(json.dumps(meta))
            runs, calls = [], []
            for j, a in enumerate(agents):
                t = 1000 * (i + 1) + 100 * j
                runs.append(dict(item="calc", agent=a, role="control", run=0, cold=True, seed=1, valid=True, ok=True, asked=0,
                                 start=t, end=t + 20, wall_s=20.0 + i, page={}))
                calls += [{"start": t + 1, "ms": ms, "model": "claude-sonnet-5-5"}, {"start": t + 5, "ms": ms, "model": "claude-sonnet-5-5"}]
            (dd / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs))
            (dd / "proxy.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
        s = summarize_demo.summarize(out, [d1, d2])
        rows = [(c["agent"], c["session"]) for c in s["configs"]]
        check(len(rows) == 3 and ("default@pre18", "20261216T200000Z") in rows, "merge: one row per configuration and session")
        check(len(s["anchors"]) == 1 and s["anchors"][0]["call_ms_ratio"] == 1.5,
              "merge: the anchor compares the same configuration across sessions (3000/2000 ms)", str(s["anchors"]))
        md = (out / "summary.md").read_text()
        check("校准锚点" in md and "2fcaf06 @ `abc`" in md and "claude-sonnet-5-5" in md and "openrouter" in md,
              "merge: the table names each configuration's session, commit, model and its bridge's own default")


def switches():
    saved = os.environ.get("ANTHROPIC_API_KEY")
    os.environ["ANTHROPIC_API_KEY"] = "placeholder-not-a-key"
    try:
        envs = {a: run_demo.agent_env(a, "m", 4000) for a in run_demo.AGENTS_REAL}
        pre18 = run_demo.agent_env("default@pre18", "m", 4000)
        unset = run_demo.agent_env("default", run_demo.BRIDGE_DEFAULT, 4000)
    finally:
        if saved is None:
            del os.environ["ANTHROPIC_API_KEY"]
        else:
            os.environ["ANTHROPIC_API_KEY"] = saved
    check("OPENSKYDIVE_AGENT" not in envs["default"], "env: default has no OPENSKYDIVE_AGENT")
    check("OPENSKYDIVE_AGENT" not in pre18 and pre18.get("OPENSKYDIVE_MODEL") == "m", "env: default@pre18 is the default agent")
    check("OPENSKYDIVE_MODEL" not in unset, "env: --model bridge-default leaves OPENSKYDIVE_MODEL unset")
    check(envs["jiuwen"].get("OPENSKYDIVE_AGENT") == "jiuwen" and envs["jiuwen"].get("OPENSKYDIVE_LOCATE") == "off",
          "env: jiuwen = fast path with the local model off")
    check(envs["jiuwen+local"].get("OPENSKYDIVE_AGENT") == "jiuwen" and "OPENSKYDIVE_LOCATE" not in envs["jiuwen+local"],
          "env: jiuwen+local leaves the local model on")
    check(envs["jiuwen+local"].get("OPENSKYDIVE_LOCATE_PRELOAD") == "1" and "OPENSKYDIVE_LOCATE_PRELOAD" not in envs["jiuwen"],
          "env: jiuwen+local preloads the model, jiuwen does not")
    same = {k for k in ("OPENSKYDIVE_PROVIDER", "OPENSKYDIVE_API_BASE", "OPENSKYDIVE_MODEL")
            if len({e.get(k) for e in envs.values()}) == 1}
    check(len(same) == 3, "env: all three use the same provider, endpoint (the recording proxy) and model")


def presets():
    p = subprocess.run([sys.executable, "-c", "import sys; sys.argv=['x','--preset','tonight','--agents','fake','--out','/dev/null/x'];"
                        "sys.path[:0]=[%r,%r]; import run_demo, argparse" % (str(HERE), str(HERE.parent / "live"))],
                       capture_output=True, text=True)
    t = run_demo.PRESETS["tonight"]
    check(t["items"] == "export,whiteboard,inbox,calc" and t["runs"] == 0 and t["seeds"] == "12" and t["informal"],
          "preset tonight: three tasks and the calculator, one pass, seed 12, labelled informal")
    check(all(i in run_demo.ITEMS for i in run_demo.PRESETS["full"]["items"].split(",")), "preset full: known items")
    check(run_demo.ITEMS["inbox"]["timeout"] == 360, "inbox: 6 minutes a run")


def end_to_end():
    items = [i for i in run_demo.ITEMS if "control" not in run_demo.ITEMS[i]] + ["calc"]
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "r"
        p = subprocess.run([sys.executable, str(HERE / "run_demo.py"), "--agents", "fake,fake:sloppy", "--items",
                            ",".join(items), "--runs", "1", "--seeds", "4,5", "--out", str(out)],
                           capture_output=True, text=True, timeout=900)
        check(p.returncode == 0, "run_demo fake: exit 0", p.stderr[-400:])
        s = json.loads((out / "summary.json").read_text())
        rate = {(c["item"], c["agent"]): c["success_rate"] for c in s["configs"]}
        for item in items:
            if item == "calc":
                skipped = [c for c in s["configs"] if c["item"] == "calc"]
                check(all(c["skipped"] for c in skipped), "calc: reported as skipped offline")
                continue
            check(rate.get((item, "fake")) == 1.0, f"{item}: fake (right) succeeds every run", str(rate.get((item, "fake"))))
            check(rate.get((item, "fake:sloppy")) == 0.0, f"{item}: fake:sloppy fails every run",
                  str(rate.get((item, "fake:sloppy"))))
        runs = [json.loads(l) for l in open(out / "runs.jsonl")]
        demo = [r for r in runs if not r.get("skipped")]
        check(all(r["page"].get("schema") == "openskydive.demo/1" for r in demo), "runs.jsonl: every run has the page's result")
        check(all({"item", "agent", "run", "seed", "wall_s", "ending", "ok", "valid", "asked"} <= r.keys() for r in demo),
              "runs.jsonl: the fields the summary reads")
        seeds = {(r["agent"], r["item"]): [] for r in demo}
        for r in demo:
            seeds[(r["agent"], r["item"])].append(r["seed"])
        check(len({tuple(v) for v in seeds.values()}) == 1, "the same seeds for every agent and item")
        check(len(list((out / "pages").glob("*.json"))) == len(demo), "one page result file per run")


if __name__ == "__main__":
    unit()
    merged()
    switches()
    presets()
    if "--no-e2e" not in sys.argv:
        end_to_end()
    print(f"{'FAIL' if failures else 'PASS'}  {len(failures)} failed")
    sys.exit(1 if failures else 0)
