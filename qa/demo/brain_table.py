#!/usr/bin/env python3
"""One table from many run_brain.py / run_haiku.py runs: item x model, passes, mean time, cost, false claims.

  python3 qa/demo/brain_table.py DIR [DIR ...]

Each DIR is a run's --out folder (its summary.json) or a folder of them. A summary with brain_usd is the realtime
brain's, one with usd the jiuwen+Haiku baseline's. Mean time is over all runs, passed or not; cost is the total.
False claims and questions back are run_demo.claim_check's; "gate asked" is the gate's own questions.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path


def summaries(paths: list[str]) -> list[dict]:
    found = []
    for p in map(Path, paths):
        for f in ([p / "summary.json"] if (p / "summary.json").exists() else sorted(p.glob("*/summary.json"))):
            s = json.loads(f.read_text())
            s["model"] = "brain" if "brain_usd" in s else "haiku"
            s["dir"] = str(f.parent)
            found.append(s)
    return found


def table(found: list[dict]) -> str:
    rows = defaultdict(list)
    for s in found:
        rows[(s.get("item"), s["model"])].append(s)
    out = ["| item | model | pass | mean s | cost $ | false claims | questions back | gate asked |",
           "|---|---|---|---|---|---|---|---|"]
    for (item, model), rs in sorted(rows.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        times = [r["wall_s"] for r in rs if r.get("wall_s") is not None]
        cost = sum(float(r.get("brain_usd", r.get("usd")) or 0) for r in rs)
        out.append(f"| {item} | {model} | {sum(1 for r in rs if r.get('ok'))}/{len(rs)} | "
                   f"{round(sum(times) / len(times), 1) if times else '–'} | {cost:.3f} | "
                   f"{sum(1 for r in rs if r.get('false_claim'))} | {sum(1 for r in rs if r.get('asked_back'))} | "
                   f"{sum(int(r.get('asked') or 0) for r in rs)} |")
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    print(table(summaries(sys.argv[1:])))
