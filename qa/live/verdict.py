"""Pass/fail of one live QA run against a baseline, and writing a baseline.

A baseline (qa/live/baseline.json) holds, per config key "<task>/<agent>" (any agent value, e.g.
"form/jiuwen:plan"), the numbers a later run must keep, each bound to the commit, model and results
directory it came from. Rules, per config present in both:

  FAIL       warm success rate below the baseline's (e.g. 3/3 then 2/3); click: accuracy more than
             5 points lower
  SLOWER     warm median wall time more than 30 % above the baseline's, or median cloud calls more
             than 2 above; click: hits/min more than 30 % lower or mean reaction more than 30 % higher
  UNTRUSTED  fewer than half of the planned warm runs valid (paused, reset failed), or a model that
             differs from the baseline's (the numbers are then not comparable), a config whose task
             run crashed, no warm runs planned, or a planned config with no result (NO_RESULT)
  PASS       none of these

A config with no baseline (NO_BASELINE, such as default:anthropic before its first baseline) is judged on
its own runs: FAIL if any valid warm run failed (the bar a baseline of n/n sets), UNTRUSTED by the rules
above that need no baseline; else NO_BASELINE, with its times not judged. In every config a cold run that
was valid and failed is FAIL.

30 %: warm runs of one config spread by about +-20 % (form, fast agent: 14.8-18.0 s), so a tighter
threshold would flag noise. Configs only in the baseline are reported as "not run". Overall: FAIL or SLOWER anywhere -> exit 1; else UNTRUSTED anywhere, or no config
compared at all -> exit 2; else 0. A baseline changes only through write_baseline (summarize.py --write-baseline).
"""
from __future__ import annotations

import json, time
from pathlib import Path

SLOWER_PCT = 30.0
MORE_CALLS = 2
ACCURACY_DROP = 5.0
VALID_SHARE = 0.5


def config_numbers(c: dict) -> dict:
    """The numbers of one summary config that a baseline keeps."""
    n = {"success": c["warm_ok"] / c["warm_valid"] if c.get("warm_valid") else None,
         "warm_ok": c.get("warm_ok"), "warm_valid": c.get("warm_valid")}
    if c["task"] == "click":
        n.update(clicks_per_min=c.get("clicks_per_min_med"), reaction_mean_ms=c.get("reaction_mean_ms_med"),
                 accuracy_pct=c.get("accuracy_pct_med"))
    else:
        n.update(wall_s=c.get("wall_s_med"), calls=c.get("calls_med"))
    return n


def judge(summary: dict, baseline: dict, planned_warm: int, planned=(), exits=None) -> dict:
    """Verdict for every config of a summary against a baseline.

    planned: the configs run.py set out to run; one with no result is NO_RESULT, which is UNTRUSTED.
    exits: run.py's exit code of each config's task run; not 0 (it crashed) makes the config UNTRUSTED.
    """
    rows, base, exits = [], baseline.get("configs", {}), exits or {}
    for c in summary["configs"]:
        key, now = c["key"], config_numbers(c)
        b = base.get(key)
        reasons, verdict = [], "PASS" if b is not None else "NO_BASELINE"

        def flag(level, text):
            nonlocal verdict
            reasons.append(f"{level}: {text}")
            order = ["NO_BASELINE", "PASS", "UNTRUSTED", "SLOWER", "FAIL"]
            verdict = max(verdict, level, key=order.index)

        if b is None:
            reasons.append("NO_BASELINE: no baseline for this config, so only its own successes are judged")
        elif c["task"] != "click" and b.get("model") and summary.get("model") and b["model"] != summary["model"]:
            flag("UNTRUSTED", f"model {summary['model']} differs from the baseline's {b['model']}")
        if exits.get(key):
            flag("UNTRUSTED", f"its task run exited {exits[key]}, so runs may be missing")
        if planned_warm < 1:
            flag("UNTRUSTED", "no warm runs were planned (--warm 0), so nothing was compared")
        valid = now["warm_valid"] or 0
        if planned_warm and valid < VALID_SHARE * planned_warm:
            flag("UNTRUSTED", f"only {valid} of {planned_warm} warm runs valid")
        failed_cold = [r for r in c.get("cold") or [] if r.get("valid") and not r.get("ok")]
        if failed_cold:
            flag("FAIL", "the cold run failed")
        if b is None:
            if now["success"] is not None and now["warm_ok"] < now["warm_valid"]:
                flag("FAIL", f"success {now['warm_ok']}/{now['warm_valid']}: with no baseline, every valid warm run must succeed")
            rows.append({"key": key, "verdict": verdict, "reasons": reasons, "now": now})
            continue
        if now["success"] is not None and b.get("success") is not None and now["success"] < b["success"] - 1e-9:
            flag("FAIL", f"success {now['warm_ok']}/{now['warm_valid']} below the baseline's {b['warm_ok']}/{b['warm_valid']}")
        if not b.get("warm_ok"):
            flag("UNTRUSTED", "the baseline never succeeded, so its times are not comparable")
        elif c["task"] == "click":
            if _lower(now.get("accuracy_pct"), b.get("accuracy_pct"), absolute=ACCURACY_DROP):
                flag("FAIL", f"accuracy {now['accuracy_pct']} % vs {b['accuracy_pct']} % (more than {ACCURACY_DROP:g} points lower)")
            if _lower(now.get("clicks_per_min"), b.get("clicks_per_min"), pct=SLOWER_PCT):
                flag("SLOWER", f"hits/min {now['clicks_per_min']} vs {b['clicks_per_min']} (more than {SLOWER_PCT:g} % lower)")
            if _higher(now.get("reaction_mean_ms"), b.get("reaction_mean_ms"), pct=SLOWER_PCT):
                flag("SLOWER", f"mean reaction {now['reaction_mean_ms']} ms vs {b['reaction_mean_ms']} ms (more than {SLOWER_PCT:g} % higher)")
        else:
            if _higher(now.get("wall_s"), b.get("wall_s"), pct=SLOWER_PCT):
                flag("SLOWER", f"median {now['wall_s']} s vs {b['wall_s']} s (more than {SLOWER_PCT:g} % slower)")
            if now.get("calls") is not None and b.get("calls") is not None and now["calls"] > b["calls"] + MORE_CALLS:
                flag("SLOWER", f"median {now['calls']} cloud calls vs {b['calls']} (more than {MORE_CALLS} more)")
        rows.append({"key": key, "verdict": verdict, "reasons": reasons, "now": now,
                     "baseline": {k: b.get(k) for k in ("commit", "model", "source")}})
    run_keys = {c["key"] for c in summary["configs"]}
    for key in [k for k in planned if k not in run_keys]:
        exit_note = f" (its task run exited {exits[key]})" if exits.get(key) else ""
        rows.append({"key": key, "verdict": "UNTRUSTED", "reasons": [f"NO_RESULT: planned, but no run was recorded{exit_note}"]})
    for key in sorted(set(base) - run_keys - set(planned)):
        rows.append({"key": key, "verdict": "NOT_RUN", "reasons": ["NOT_RUN: in the baseline, not in this run"]})
    vs = {r["verdict"] for r in rows}
    overall = "FAIL" if vs & {"FAIL", "SLOWER"} else "UNTRUSTED" if "UNTRUSTED" in vs else "PASS" if "PASS" in vs else "NO_BASELINE"
    return {"overall": overall, "exit_code": {"FAIL": 1, "UNTRUSTED": 2, "NO_BASELINE": 2}.get(overall, 0), "rows": rows,
            "baseline_file": baseline.get("_path")}


def _higher(now, base, pct):
    return now is not None and base is not None and base > 0 and now > base * (1 + pct / 100)


def _lower(now, base, pct=None, absolute=None):
    if now is None or base is None:
        return False
    return now < base - absolute if absolute is not None else base > 0 and now < base * (1 - pct / 100)


def load_baseline(path: Path) -> dict | None:
    if not path.exists():
        return None
    b = json.loads(path.read_text())
    b["_path"] = str(path)
    return b


def _rel(p: str) -> str:
    repo = Path(__file__).resolve().parents[2]
    try:
        return str(Path(p).resolve().relative_to(repo))
    except ValueError:
        return str(p)


def write_baseline(path: Path, summaries: list[tuple[str, dict]]) -> dict:
    """Store the configs of one or more summaries into the baseline, replacing the same keys and keeping
    the others; a later summary replaces an earlier one. Configs without a successful warm run are skipped."""
    old = load_baseline(path) or {}
    configs = dict(old.get("configs", {}))  # keys not in these summaries are kept
    for source, s in summaries:
        for c in s["configs"]:
            if not c.get("warm_ok"):  # no success: its times are those of failures, useless as a bar
                continue
            configs[c["key"]] = {**config_numbers(c), "commit": s["commit"], "model": s["model"], "source": _rel(source)}
    b = {"written": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rules": {
            "slower_pct": SLOWER_PCT, "more_calls": MORE_CALLS, "accuracy_drop_points": ACCURACY_DROP,
            "valid_share": VALID_SHARE},
         "configs": configs, "previous_written": old.get("written")}
    path.write_text(json.dumps(b, indent=1, ensure_ascii=False) + "\n")
    return b


def verdict_lines(v: dict) -> list[str]:
    out = [f"**verdict: {v['overall']}** (exit {v['exit_code']}; baseline {v.get('baseline_file') or 'none'})", ""]
    for r in v["rows"]:
        src = r.get("baseline") or {}
        tail = f" — baseline {src.get('commit', '')[:7]} {src.get('model', '')} {src.get('source', '')}" if src else ""
        out.append(f"- `{r['key']}` " + ("; ".join(r["reasons"]) if r["reasons"] else r["verdict"]) + tail)
    return out
