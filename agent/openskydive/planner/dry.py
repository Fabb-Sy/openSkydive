"""Dry run of the planner against a local test page, with a fake executor.

    python -m openskydive.planner.dry [--model claude-haiku-5-5] [--tasks 1,2,3]

Serves ``dry_page.html`` on 127.0.0.1, opens it in Safari, observes it through the CUA driver
(tree) and the screen stream (pixels), and lets the real planner model decide steps. No input
is sent to the machine: the fake executor applies each action to the page's state through the
local server (what an element click would have done), and a stand-in resolver plays the fast
click engine (it "finds" the canvas star only when the description mentions a star; it checks
the planner's choice of ``target`` over ``element``, not localisation).

Needs the extras ``cua`` and ``planner``, Accessibility for the driver, Screen Recording for the
capture helper, and ``ANTHROPIC_API_KEY`` in the environment. Without the key it only measures
the observation.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

from openskydive.actions import Action

from .dry_page import DryPage
from .loop import run_task
from .model import DEFAULT_MODEL, endpoint_label, have_credentials, make_model, needed_variable
from .observe import Observation, make_observation
from .planner import Planner, _element_line

TASKS = {
    "1": "Enter the name Ada, choose Banana, then submit the form.",
    "2": "Turn on the star that is drawn below the fruit buttons, then choose Cherry.",
    "3": "Log in on this page with my password.",
}


def window_bounds(computer, app: str) -> tuple[float, float, float, float] | None:
    """Screen-point bounds of the app's front window, from the driver's element details."""
    text = computer.app(app).read(view="tree").read_details(element=0).text
    m = re.search(r'"geometry\.bounds": (\{[^}]*\})', text)
    if not m:
        return None
    b = json.loads(m.group(1))
    return (b["x"], b["y"], b["width"], b["height"])


class FakeExecutor:
    """Applies actions to the dry page's state; never touches the real mouse or keyboard."""

    def __init__(self, page: DryPage):
        self.page = page
        self.obs: Observation | None = None
        self.last_target = ""
        self.log: list[str] = []

    def __call__(self, a: Action) -> dict:
        line = _element_line(self.obs, a.element) if a.element else ""
        op = None
        if a.kind == "type" and "Name" in line:
            op = {"op": "name", "value": a.text}
        elif a.kind in ("click", "double_click") and a.element:
            for fruit in ("Apple", "Banana", "Cherry"):
                if re.search(rf"\b{fruit}\b", line):
                    op = {"op": "fruit", "value": fruit}
            if re.search(r"button Submit\b", line):
                op = {"op": "submit"}
            if "Delete everything" in line:
                op = {"op": "delete"}
        elif a.kind == "click" and a.point is not None and "star" in self.last_target.lower():
            op = {"op": "star"}
        self.log.append(f"{a.kind} {a.element or a.target or ''} -> {op}")
        if op:
            self.page.apply(op)
            time.sleep(0.6)  # let the page poll and re-render before the next observation
            return {"ok": True, "detail": "risky step confirmed (dry run)" if a.risky else ""}
        return {"ok": True, "detail": "no visible effect expected" if a.kind in ("click", "type") else ""}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default="low")
    ap.add_argument("--tasks", default="1,2,3")
    ap.add_argument("--screenshot", default="always", choices=["always", "thin", "never"])
    ap.add_argument("--max-steps", type=int, default=10)
    ap.add_argument("--out", default="planner-dry-runs", help="directory for JSONL transcripts")
    args = ap.parse_args(argv)

    os.environ.setdefault("COMPUTER_USE_POINTER", "0")
    from computer_use import Computer  # extra "cua"

    from openskydive.streams import ScreenStream

    keyed = have_credentials()
    if keyed:
        print(f"planner: each step sends the task, the accessibility-tree text of Safari and a "
              f"downscaled screenshot of its window to {endpoint_label(args.model)}.", file=sys.stderr)
    else:
        print(f"{needed_variable()} is not set: measuring the observation only, no model calls.", file=sys.stderr)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    page = DryPage().start()
    subprocess.run(["open", "-a", "Safari", page.url], check=True)
    time.sleep(3)
    summary = []
    with Computer() as computer:
        bounds = window_bounds(computer, "Safari")
        stream = ScreenStream(region=bounds).start() if bounds else None
        try:
            if stream:
                stream.wait_newer(-1, timeout=5)
            frames = (lambda: stream.latest()) if stream else None

            def observe() -> Observation:
                raw = computer.app("Safari").read(view="tree").text
                obs = make_observation(raw, frames() if frames else None, app="Safari", screenshot=args.screenshot)
                fake.obs = obs
                return obs

            fake = FakeExecutor(page)
            if not keyed:
                t0 = time.perf_counter()
                obs = observe()
                print(json.dumps({"observe_ms": round((time.perf_counter() - t0) * 1000), **obs.summary()}))
                return 0

            planner = Planner(make_model(args.model, effort=args.effort or None))

            def resolve(pixels, desc):  # stand-in for the fast click engine
                fake.last_target = desc
                if "star" in desc.lower():
                    return (pixels.shape[1] * 0.1, pixels.shape[0] * 0.5, 0.9)
                return None

            for tid in args.tasks.split(","):
                page.apply({"op": "reset"})
                time.sleep(0.6)
                fake.log.clear()
                path = out / f"task{tid}_{time.strftime('%Y%m%dT%H%M%S')}.jsonl"
                r = run_task(TASKS[tid], observe=observe, plan=planner, execute=fake, resolve=resolve,
                             max_steps=args.max_steps, transcript=path)
                row = {"task": tid, "status": r.status, "text": r.text, "steps": len(r.steps),
                       "plan_ms": [round(x) for x in r.latencies_ms], "usage": r.usage,
                       "actions": [f"{s.action.kind} element={s.action.element} target={s.action.target!r} "
                                   f"risky={s.action.risky} -> {s.result}" for s in r.steps],
                       "page_state": dict(page.state), "transcript": str(path)}
                summary.append(row)
                print(json.dumps(row, ensure_ascii=False, indent=1))
        finally:
            if stream:
                stream.close()
            page.close()
    lat = [x for row in summary for x in row["plan_ms"]]
    if lat:
        n = len(lat)
        tok_in = sum(r["usage"].get("input_tokens", 0) + r["usage"].get("cache_read_input_tokens", 0)
                     + r["usage"].get("cache_creation_input_tokens", 0) for r in summary)
        tok_out = sum(r["usage"].get("output_tokens", 0) for r in summary)
        cached = sum(r["usage"].get("cache_read_input_tokens", 0) for r in summary)
        print(f"steps {n}, plan latency median {statistics.median(lat):.0f} ms (min {min(lat)}, max {max(lat)}), "
              f"tokens/step in {tok_in / n:.0f} (cache read {cached / n:.0f}) out {tok_out / n:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
