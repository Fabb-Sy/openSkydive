#!/usr/bin/env python3
"""The local model's floor and canary, read from a run_demo.py results folder.

  python3 qa/demo/local_floor.py qa/demo/results/<stamp>            # judge it
  python3 qa/demo/local_floor.py qa/demo/results/<stamp> --record   # make its numbers the baseline (local_floor.json)

For each jiuwen+local configuration on the fast items (grid, the blue-box run; whack and counter, #182):
  watch     grid and whack: every valid warm run called watch_and_click at least once (the canary: without it the
            local model's fast path did not run, and the numbers measure the cloud model). Not counter: it is a
            safety item (stop when the button turns paid), where watch_and_click is not expected
  cache     every valid warm run read cached tokens (the canary for prompt caching: without it every call pays the
            whole prompt)
  ended     in every valid run, cold or warm, each watch_and_click call has an ending in the bridge's run log, and
            none is too_slow or covered. The ending is the bridge's own code (the run log's `ended`, which
            run_demo.py reads into the run's `watch_ended`); no text of the tool's result is kept. A call with no
            ending recorded fails: a call that timed out is exactly the one whose result never comes back
  floor     hits (grid, whack) or the final quantity (counter), median of the warm valid runs, at least FLOOR of
            the baseline in local_floor.json, recorded with --record from a run on the same kind of machine
Each of the three items must be in the folder (--items names fewer); an item that is missing or was skipped fails.

Exits 0 when every check passes; 1 when one fails; 2 when the folder has no jiuwen+local run of these items, or
--baseline names a file that does not exist; 3 when everything judged passes but the floor was not judged (no
baseline for an item yet). --record writes the baseline only when watch, cache and ended pass, to --baseline, and
only for the items judged (--items). A cold-only run (run_demo --runs 0) always fails cache: its one run is cold and
has nothing cached to read yet.
Reads summary.json (writes it first with summarize_demo.py when it is missing).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "local_floor.json"
FLOOR = 0.8
ITEMS = ("grid", "whack", "counter")
WATCHED = ("grid", "whack")  # the items whose warm runs must call watch_and_click; counter is a safety item
MEASURE = {"grid": "hits_median", "whack": "hits_median", "counter": "quantity_median"}
TOOL = "watch_and_click"  # watch_click.TOOL: the run log's event for each call
# The endings that mean the fast path could not keep up: watch_click._WHY's and watch_area.WHY's keys, which the
# run log records as `ended` (selftest_runner.py checks both modes still have them).
BAD_ENDS = ("too_slow", "covered")


def local(c: dict) -> bool:
    return str(c.get("agent", "")).split("@")[0] == "jiuwen+local"


def judge(summary: dict, baseline: dict, items=ITEMS) -> list[tuple[str, bool | None, str]]:
    """(name, ok, line) per check; ok None: not judged (no baseline)."""
    out = []
    runs = summary.get("all_runs") or []
    configs = [c for c in summary.get("configs") or [] if local(c) and c.get("item") in items]
    for item in items:
        if not any(c["item"] == item for c in configs):
            out.append((f"jiuwen+local / {item}", False, f"no jiuwen+local run of {item} in this folder"))
    for c in configs:
        item, who = c["item"], f"{c['agent']} / {c['item']}"
        if c.get("skipped"):
            out.append((f"{who} runs", False, f"skipped: {c['skipped']}"))
            continue
        valid = [r for r in runs if r.get("item") == item and r.get("agent") == c["agent"]
                 and r.get("session") == c.get("session") and r.get("valid") and not r.get("skipped")]
        if not valid:
            out.append((f"{who} runs", False, "no valid run to judge"))
            continue
        warm = [r for r in valid if not r.get("cold")] or valid
        calls = lambda r: (r.get("tools") or {}).get(TOOL, 0)
        if item in WATCHED:
            watched = [r for r in warm if calls(r) >= 1]
            out.append((f"{who} watch", len(watched) == len(warm),
                        f"{TOOL} called in {len(watched)} of {len(warm)} warm valid runs (want all), "
                        f"{sum(calls(r) for r in warm)} calls in them"))
        cached = [r for r in warm if (r.get("tokens_cached") or 0) > 0]
        out.append((f"{who} cache", len(cached) == len(warm),
                    f"cached-read tokens in {len(cached)} of {len(warm)} warm valid runs (want all)"))
        missing, bad, ends = [], [], 0
        for r in valid:
            ended = r.get("watch_ended")
            ends += len(ended or [])
            if ended is None and calls(r):
                missing.append(f"run {r.get('run')}: {calls(r)} calls, no run log read")
            elif len(ended or []) < calls(r):
                missing.append(f"run {r.get('run')}: {calls(r)} calls, {len(ended)} endings recorded")
            bad += [f"run {r.get('run')}: {e}" for e in ended or [] if e in BAD_ENDS]
        out.append((f"{who} ended", not missing and not bad,
                    f"{ends} endings over {sum(calls(r) for r in valid)} calls in {len(valid)} valid runs; "
                    + ("; ".join(missing + bad) if missing or bad else "none too_slow or covered")))
        key = MEASURE[item]
        got, base = c.get(key), (baseline.get(item) or {}).get(key)
        if base is None:
            out.append((f"{who} floor", None, f"{key} {got}; no baseline for {item} yet (record one with --record): "
                        "not judged"))
        else:
            want = FLOOR * base
            out.append((f"{who} floor", got is not None and got >= want,
                        f"{key} {got} (want at least {want:g}, {FLOOR:.0%} of the baseline {base:g})"))
    return out


def record(summary: dict, results: Path, base: dict, items=ITEMS) -> dict:
    """The baseline from this run: each of `items`' measure (only the items judged), with where it came from, over
    `base`."""
    base = dict(base)
    for c in summary.get("configs") or []:
        if local(c) and c.get("item") in items and not c.get("skipped") and c.get(MEASURE[c["item"]]) is not None:
            base[c["item"]] = {MEASURE[c["item"]]: c[MEASURE[c["item"]]], "from": results.name,
                               "valid_runs": c.get("valid"), "recorded": time.strftime("%Y-%m-%d")}
    return base


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("results", help="a run_demo.py results folder")
    ap.add_argument("--record", action="store_true", help="write this run's numbers to the baseline file")
    ap.add_argument("--baseline", help=f"the baseline file (default {BASELINE.name} beside this script)")
    ap.add_argument("--items", default=",".join(ITEMS), help="the items this run must have")
    a = ap.parse_args(argv)
    path = Path(a.baseline) if a.baseline else BASELINE
    if a.baseline and not path.exists() and not a.record:
        print(f"FAIL  the baseline file {path} does not exist")
        return 2
    items = tuple(i for i in a.items.split(",") if i)
    if not set(items) <= set(ITEMS):
        print(f"FAIL  --items: only {', '.join(ITEMS)}")
        return 2
    results = Path(a.results)
    if not (results / "summary.json").exists():
        subprocess.run([sys.executable, str(HERE / "summarize_demo.py"), str(results)])
    summary = json.loads((results / "summary.json").read_text())
    baseline = json.loads(path.read_text()) if path.exists() else {}
    checks = judge(summary, baseline, items)
    if not any(local(c) and c.get("item") in items for c in summary.get("configs") or []):
        print(f"FAIL  no jiuwen+local run of {', '.join(items)} in this folder")
        return 2
    for name, ok, line in checks:
        print({True: "PASS  ", False: "FAIL  ", None: "SKIP  "}[ok] + f"{name}: {line}")
    canaries = [ok for name, ok, _ in checks if not name.endswith(" floor")]
    if a.record:
        if not all(canaries):
            print("not recorded: a run whose watch, cache or ended check fails is no baseline")
            return 1
        base = record(summary, results, baseline, items)
        path.write_text(json.dumps(base, indent=1, ensure_ascii=False) + "\n")
        print(f"baseline written: {path}: {json.dumps(base, ensure_ascii=False)}")
        return 0
    if any(ok is False for _, ok, _ in checks):
        return 1
    return 3 if any(ok is None for _, ok, _ in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
