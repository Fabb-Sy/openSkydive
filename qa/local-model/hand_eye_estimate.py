"""Offline estimate: how many model calls run_plan's ``looks`` check (the local eye) would save in the five demos.

Input: ``hand_eye_traces.json``, the model calls and overlay steps of the five live demos (inbox, calc, form,
export, whiteboard) as run on a Mac on 2026-12-19, one run per item on each of seven heads (qa/demo runner,
jiuwen+local, Haiku 5.5). Nothing runs here: no model, no desktop, no eye. ``python3 hand_eye_estimate.py``.

What it assumes, item by item (only what the eye was measured to read right counts: ticked, pending, pressed):

* **inbox** (drawn in a canvas: the tree shows no checkbox). After a call that ticks rows, the next call in every
  run only scrolls on or presses Archive, both already known from what the model had read; it waited for a
  screenshot to see the ticks. With ``looks`` (``ticked``) on each tick, those two calls become one run_plan:
  the tick steps, each confirmed by the eye, then the scroll or the Archive step (risky, so still asked). The
  scroll that follows another scroll (to find a row) and the reads after Archive (did it work, is the toast
  gone) are not the eye's to answer and stay.
* **calc**: already one run_plan with tree_text checks; nothing for the eye.
* **form**: the fruit buttons carry aria-pressed, so tree_text already reads them; the star is drawn in a canvas
  and "lit" is not one of the eye's questions; Submit's result is not either. Nothing for the eye.
* **export**: "did the download start", "did the dialog close": not the eye's. Nothing.
* **whiteboard**: which tool or colour is selected was measured and the eye got it wrong (16 of 24); drawing and
  dragging results are not its questions. Nothing.

Time: a saved call saves its model time (``ms``) and ``ROUND`` of the agent's own turn around it. Each eye check
adds two window pictures and two answers (one look before the click, so a row already ticked is not clicked, and
one after it; ``PICTURE``, desktop 12-16 p50; ``ANSWER``, GB10 12-19) and the tree read run_plan makes after every
check (``TREE``). Ticks named in a step title are counted from it.

Runs: one per head and item; where an item was run again on a head (inbox on 1f125cb, whose first run failed),
the rerun replaces it. The numbers are an upper bound under the assumption above (the model chains the steps);
whether it does is for a live run to show.

Two cases for the eye's load: preloaded (ready before the task, as it is now loaded when a task starts); and loaded at its
first check, which then cannot tell (the plan goes back to the model, as without the eye) and makes the eye ready
``LOAD`` seconds later; a merge before then is not made.
"""

import json
import re
import statistics
import sys
from pathlib import Path

PICTURE = 0.18  # s, one window picture through the driver (desktop 12-16: p50 179 ms)
ANSWER = 0.044  # s, one eye answer, preprocessing included (GB10 12-19)
TREE = 0.18  # s, the tree read after a check (as a picture read; not measured apart)
ROUND = 0.25  # s, the agent's own work around one model call besides the call (rough)
LOAD = 30.0  # s, the eye's load (GB10 12-19: 23-30 s warm, 28-30 s cold)
ITEMS = ("inbox", "calc", "form", "export", "whiteboard")
NUMBERS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def ticks(title: str) -> int:
    """How many rows a tick step's title says it ticks; names joined by 和 or 、 count each; else 1."""
    found = re.search(r"(\d+)|([一两二三四五六七八九十])\s*(?:条|张|个|封)", title)
    if found:
        return int(found.group(1)) if found.group(1) else NUMBERS[found.group(2)]
    return 1 + title.count("和") + title.count("、")


def ticks_rows(call: dict) -> bool:
    return any(step.startswith("勾选") for step in call["steps"])


def follows_on(call: dict) -> bool:
    """A call that only scrolls on or presses Archive: known before it, once the ticks are confirmed."""
    return bool(call["steps"]) and all(("滚动" in s and "小幅" not in s and "小步" not in s) or "归档" in s
                                       for s in call["steps"])


def estimate(run: dict, preloaded: bool) -> dict:
    calls = run["calls"]
    saved, checks, ready_at = [], 0, None
    if run["item"] == "inbox":
        for i, call in enumerate(calls[:-1]):
            if not ticks_rows(call):
                continue
            done_at = call["at_s"] + call["ms"] / 1000  # the plan's checks run after the call's answer
            if ready_at is None:  # the first looks check: it starts the load when not preloaded
                ready_at = done_at if preloaded else done_at + LOAD
            if done_at < ready_at:
                continue  # the eye is loading: the check cannot tell at once, and the model looks as before
            checks += sum(ticks(s) for s in call["steps"] if s.startswith("勾选"))
            if follows_on(calls[i + 1]):
                saved.append(calls[i + 1])
    eye_s = checks * (2 * (PICTURE + ANSWER) + TREE)
    saved_s = sum(c["ms"] / 1000 + ROUND for c in saved)
    steps = sum(len(c["steps"]) for c in calls) or 1
    after_wall = run["wall_s"] - saved_s + eye_s
    return {"calls": len(calls), "after_calls": len(calls) - len(saved), "wall": run["wall_s"],
            "after_wall": after_wall, "model_s": sum(c["ms"] for c in calls) / 1000,
            "after_model_s": sum(c["ms"] for c in calls) / 1000 - sum(c["ms"] for c in saved) / 1000,
            "checks": checks, "steps": steps}


def main(path: Path) -> None:
    data = json.loads(path.read_text())
    runs = list({(r["head"], r["item"]): r for r in data["runs"]}.values())  # a rerun replaces its first run
    heads = sorted({r["head"] for r in runs})
    print(f"Source: {data['source']}. {len(runs)} runs, heads {', '.join(heads)}.\n")
    for preloaded in (True, False):
        print(f"## Eye {'preloaded' if preloaded else 'loaded at its first check (+%g s)' % LOAD}\n")
        print("| Demo | Runs | Model calls before → after (median) | Total calls before → after | "
              "Wall s before → after (median) | Per step s before → after (median) | Eye checks (median) |")
        print("|---|---|---|---|---|---|---|")
        total_before = total_after = 0
        for item in ITEMS:
            found = [estimate(r, preloaded) for r in runs if r["item"] == item]
            if not found:
                continue
            before = sum(f["calls"] for f in found)
            after = sum(f["after_calls"] for f in found)
            total_before, total_after = total_before + before, total_after + after
            med = lambda key: statistics.median(f[key] for f in found)  # noqa: E731
            per_before = statistics.median(f["wall"] / f["steps"] for f in found)
            per_after = statistics.median(f["after_wall"] / f["steps"] for f in found)
            print(f"| {item} | {len(found)} | {med('calls'):g} → {med('after_calls'):g} | {before} → {after} "
                  f"({(after - before) / before:+.0%}) | {med('wall'):.1f} → {med('after_wall'):.1f} | "
                  f"{per_before:.2f} → {per_after:.2f} | {med('checks'):g} |")
        print(f"| **all five** | | | **{total_before} → {total_after} ({(total_after - total_before) / total_before:+.0%})** "
              "| | | |\n")
    print("## Per demo set (each head's five demos)\n")
    print("| Head | Calls before → after (preloaded) | → after (loaded at first check) |")
    print("|---|---|---|")
    for head in heads:
        mine = [r for r in runs if r["head"] == head]
        if {r["item"] for r in mine} != set(ITEMS):
            continue
        hot = [estimate(r, True) for r in mine]
        cold = [estimate(r, False) for r in mine]
        print(f"| {head} | {sum(f['calls'] for f in hot)} → {sum(f['after_calls'] for f in hot)} | "
              f"{sum(f['after_calls'] for f in cold)} |")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("hand_eye_traces.json"))
