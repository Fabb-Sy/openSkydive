#!/usr/bin/env python3
"""The local model's floor and canary, read from a run_demo.py results folder.

  python3 qa/demo/local_floor.py qa/demo/results/<stamp>            # judge it
  python3 qa/demo/local_floor.py qa/demo/results/<stamp> --record   # make its numbers the baseline (local_floor.json)

For each jiuwen+local configuration on the fast items (grid, the blue-box run; whack and counter, #182), over its
valid runs:
  watch     the cloud model called watch_and_click at least once (the canary: without it the local model's fast
            path did not run at all, and the numbers measure the cloud model)
  cache     cached-read tokens > 0 (the canary for prompt caching: without it every call pays the whole prompt)
  ended     no watch_and_click call stopped because it was too slow or covered (model_proxy.py's watch_ends, the
            stop sentence of each result); one with no stop recorded fails too, since nothing says why it stopped
  floor     hits (grid, whack) or the final quantity (counter), median of the warm runs, at least FLOOR of the
            baseline in local_floor.json, recorded with --record from a run on the same kind of machine; with no
            baseline for the item the line says so and does not fail
Prints one line per check and exits 0 when all pass, 1 when one fails, 2 when the folder has no such
configuration. Reads summary.json (writes it first with summarize_demo.py when it is missing).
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
MEASURE = {"grid": "hits_median", "whack": "hits_median", "counter": "quantity_median"}
# The stop sentences of the endings that mean the fast path could not keep up (bridge/openskydive_bridge
# watch_click._WHY and watch_area.WHY; selftest_runner.py checks they are still the bridge's own words).
BAD_ENDS = {
    "too_slow": ("the model answered too late for the picture it looked at, twice",
                 "the pictures were too old to click on, several in a row"),
    "covered": ("something came over the control", "something came over the area"),
}


def bad_end(sentence: str) -> str | None:
    """The bad ending a watch_and_click stop sentence names, or None."""
    return next((name for name, texts in BAD_ENDS.items() if any(t in sentence for t in texts)), None)


def judge(summary: dict, baseline: dict) -> list[tuple[str, bool | None, str]]:
    """(name, ok, line) per check; ok None: not judged (no baseline)."""
    out = []
    runs = summary.get("all_runs") or []
    for c in summary.get("configs") or []:
        if str(c.get("agent", "")).split("@")[0] != "jiuwen+local" or c.get("item") not in ITEMS or c.get("skipped"):
            continue
        item, who = c["item"], f"{c['agent']} / {c['item']}"
        valid = [r for r in runs if r.get("item") == item and r.get("agent") == c["agent"]
                 and r.get("session") == c.get("session") and r.get("valid") and not r.get("skipped")]
        if not valid:
            out.append((f"{who} runs", False, "no valid run to judge"))
            continue
        calls = c.get("watch_calls") or 0
        out.append((f"{who} watch", calls >= 1, f"watch_and_click called {calls} times (want at least 1)"))
        cached = c.get("tokens_cached")
        out.append((f"{who} cache", bool(cached), f"cached-read tokens {cached} (want more than 0)"))
        ends = [e for r in valid for e in r.get("watch_ends") or []]
        bad = [(bad_end(e), e) for e in ends if bad_end(e)]
        if calls and not ends:
            out.append((f"{who} ended", False, "watch_and_click ran but no stop was recorded (model_proxy watch_ends)"))
        else:
            out.append((f"{who} ended", not bad, f"{len(ends)} stops, {len(bad)} too_slow or covered"
                        + (f": {bad[0][1]!r}" if bad else "")))
        key = MEASURE[item]
        got, base = c.get(key), (baseline.get(item) or {}).get(key)
        if base is None:
            out.append((f"{who} floor", None, f"{key} {got}; no baseline for {item} in local_floor.json yet "
                        "(record one with --record): not judged"))
        else:
            want = FLOOR * base
            out.append((f"{who} floor", got is not None and got >= want,
                        f"{key} {got} (want at least {want:g}, {FLOOR:.0%} of the baseline {base:g})"))
    return out


def record(summary: dict, results: Path) -> dict:
    """The baseline from this run: each fast item's measure, with where it came from."""
    base = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    for c in summary.get("configs") or []:
        if str(c.get("agent", "")).split("@")[0] == "jiuwen+local" and c.get("item") in ITEMS and c.get(MEASURE[c["item"]]) is not None:
            base[c["item"]] = {MEASURE[c["item"]]: c[MEASURE[c["item"]]], "from": results.name,
                               "valid_runs": c.get("valid"), "recorded": time.strftime("%Y-%m-%d")}
    return base


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("results", help="a run_demo.py results folder")
    ap.add_argument("--record", action="store_true", help="write this run's numbers to local_floor.json")
    ap.add_argument("--baseline", default=str(BASELINE))
    a = ap.parse_args(argv)
    results = Path(a.results)
    if not (results / "summary.json").exists():
        subprocess.run([sys.executable, str(HERE / "summarize_demo.py"), str(results)], check=True)
    summary = json.loads((results / "summary.json").read_text())
    if a.record:
        base = record(summary, results)
        Path(a.baseline).write_text(json.dumps(base, indent=1, ensure_ascii=False) + "\n")
        print(f"baseline written: {a.baseline}: {json.dumps(base, ensure_ascii=False)}")
    baseline = json.loads(Path(a.baseline).read_text()) if Path(a.baseline).exists() else {}
    checks = judge(summary, baseline)
    if not checks:
        print("FAIL  no jiuwen+local run of grid, whack or counter in this folder")
        return 2
    for name, ok, line in checks:
        print({True: "PASS  ", False: "FAIL  ", None: "SKIP  "}[ok] + f"{name}: {line}")
    return 0 if all(ok is not False for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
