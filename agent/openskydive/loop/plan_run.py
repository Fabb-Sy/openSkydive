"""``openskydive run task --mode plan``: the planner sets direction, the stream-driven path acts.

One planner call returns a short plan (:mod:`openskydive.planner.plan`). The runner then carries
it out step by step with no model call in between: it locates a visual ``target`` on the newest
frame with the fast engine (an ``element`` needs no locating, nor do type, key, wait and scroll
without a place), runs the step through the executor, and watches the stream for the step's
``expect`` (a change near the place, a change in the window, or text in the accessibility tree)
with a short timeout measured in frame arrivals, not fixed sleeps. When it holds, the next step
starts at once.

It returns to the planner only on events, with a note saying what happened:

- the plan is finished;
- an ``expect`` did not hold within its timeout, or the step failed;
- the engine found no target, or its answer is not confident (:data:`MIN_CONFIDENCE`);
- a risky step is next and the planner has not just looked at the screen (risky steps run only
  as the first step of a fresh plan, then with the user's confirmation as in step mode);
- the window changed in a way no step explains (a new window of the app, or a large part of the
  window changed when only a local change was expected).

A *stream step* (``PlanStep.stream``) is handed to ``run_stream`` instead: the fast model watches
the live screen and clicks on its own until the step ends (:mod:`openskydive.loop.stream_step`).
The planner hears what it did; it is asked again when the step ran out of time or was blocked.

The user's mouse or Esc stops the executor (epoch bump); every later step is refused as stale.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np

from openskydive.actions import Action
from openskydive.executor.risk import local_risk
from openskydive.planner.loop import RunResult, Transcript, _action_dict, _result, resolve_targets
from openskydive.planner.plan import PlanDecision, PlanStep
from openskydive.planner.planner import Step, describe

# GUI-Actor-2B confidence (benchmarks/loop/target_eval.py, 38 present + 18 absent targets on two
# web pages and Calculator): every correct answer scored 0.127 or more; answers for targets that
# are not on screen scored 0.030-0.586, and wrong controls picked for present targets 0.12-0.55.
# The score does not separate right from wrong; below 0.10 it is never right (5 of 18 absent
# targets fell there), so that is the only cut it supports. Wrong clicks are caught by the
# step's check, not by this.
MIN_CONFIDENCE = 0.10
# Pixels around a point that count as "near the target" for region_change, in screen points.
NEAR_PT = 60.0
# A change must touch at least this many sampled pixels (step 2) to count: a blinking text caret
# is about 20, a typed letter or a highlighted button hundreds.
MIN_CHANGED = 40
# Share of the window that may change on a region_change step before it counts as unexplained.
UNEXPLAINED_SHARE = 0.25
EXPECT_TIMEOUT_S = {"region_change": 1.5, "screen_change": 2.0, "tree_text": 2.5, "none": 0.0}
SAMPLE = 2


def _changed(a: np.ndarray, b: np.ndarray) -> int:
    """Sampled pixels that differ between two same-shape BGRA arrays."""
    if a.shape != b.shape:
        return a.shape[0] * a.shape[1]
    x = np.ascontiguousarray(a[::SAMPLE, ::SAMPLE]).view(np.uint32)[..., 0]
    y = np.ascontiguousarray(b[::SAMPLE, ::SAMPLE]).view(np.uint32)[..., 0]
    return int(np.count_nonzero(x != y))


def _box(frame, point, near_pt: float) -> tuple[int, int, int, int]:
    """Pixel box (x0, y0, x1, y1) around a global screen point in ``frame``."""
    h, w = frame.pixels.shape[:2]
    rx, ry = frame.region[:2]
    sx, sy = frame.scale
    cx, cy = (point[0] - rx) * sx, (point[1] - ry) * sy
    r = near_pt * sx
    return (max(0, int(cx - r)), max(0, int(cy - r)), min(w, int(cx + r)), min(h, int(cy + r)))


@dataclass
class ExpectResult:
    ok: bool
    ms: float
    frames: int = 0
    detail: str = ""
    unexplained: str = ""
    tree_reads: int = 0
    tree_ms: float = 0.0


def wait_expect(stream, base, step: PlanStep, point, read_tree: Callable[[], str] | None,
                stopped: Callable[[], bool], timeouts: dict | None = None) -> ExpectResult:
    """Watch frames newer than ``base`` until ``step.expect`` holds (or time runs out)."""
    ex = step.expect
    t0 = time.perf_counter()
    if ex.kind == "none":
        return ExpectResult(True, 0.0, detail="nothing to check")
    timeout = (timeouts or EXPECT_TIMEOUT_S)[ex.kind]
    end = t0 + timeout
    seq, frames, reads, tree_ms = base.seq, 0, 0, 0.0
    box = _box(base, point, NEAR_PT) if point is not None else None
    total = max(1, (base.pixels.shape[0] // SAMPLE) * (base.pixels.shape[1] // SAMPLE))
    last_read_seq = -1

    def done(ok, detail, unexplained=""):
        return ExpectResult(ok, (time.perf_counter() - t0) * 1000, frames, detail, unexplained, reads, round(tree_ms, 1))

    while not stopped():
        left = end - time.perf_counter()
        if left <= 0:
            break
        f = stream.wait_newer(seq, timeout=left)
        if f is None:
            # No new frame: the window did not change. A tree value may still have changed
            # without a repaint we could see (rare); read once before giving up.
            if ex.kind == "tree_text" and read_tree is not None and last_read_seq != seq:
                t = time.perf_counter()
                txt = read_tree()
                reads += 1
                tree_ms += (time.perf_counter() - t) * 1000
                last_read_seq = seq
                if ex.text in txt:
                    return done(True, f"tree shows {ex.text!r}")
            continue
        seq, frames = f.seq, frames + 1
        whole = _changed(base.pixels, f.pixels)
        if ex.kind == "region_change":
            x0, y0, x1, y1 = box if box is not None else (0, 0, f.pixels.shape[1], f.pixels.shape[0])
            near = _changed(base.pixels[y0:y1, x0:x1], f.pixels[y0:y1, x0:x1])
            if near >= MIN_CHANGED:
                share = whole / total
                why = f"{share:.0%} of the window changed, more than a local change" \
                    if box is not None and share > UNEXPLAINED_SHARE else ""
                return done(True, f"changed near the target ({near} sampled px)", why)
        elif ex.kind == "screen_change":
            if whole >= MIN_CHANGED:
                return done(True, f"window changed ({whole / total:.1%})")
        elif ex.kind == "tree_text" and whole >= MIN_CHANGED and read_tree is not None:
            t = time.perf_counter()
            txt = read_tree()
            reads += 1
            tree_ms += (time.perf_counter() - t) * 1000
            last_read_seq = seq
            if ex.text in txt:
                return done(True, f"tree shows {ex.text!r}")
    if stopped():
        return done(False, "stopped")
    return done(False, f"{ex.describe()} did not hold within {timeout:.1f} s ({frames} new frames)")


@dataclass
class PlanRunner:
    """Everything the runner touches, injectable for tests.

    ``observe() -> Observation`` (settle, tree, newest frame; also sets the epoch the executor
    checks), ``plan(task, obs, history, note) -> PlanDecision``, ``execute(action) -> result``
    (the executor step path, scope and confirmation included), ``resolve(pixels, description)``
    (the fast engine), ``stream`` (``latest()``, ``wait_newer()``), ``read_tree() -> str`` (the
    scoped app's tree through the executor's driver session), ``app_windows() -> int`` (normal
    windows the app has on screen), ``stopped() -> bool``, ``run_stream(spec, action) -> StreamResult`` (a
    stream step on the live screen; without it a plan with stream steps goes back to the planner).
    """

    observe: Callable
    plan: Callable
    execute: Callable[[Action], Any]
    stream: Any
    stopped: Callable[[], bool]
    resolve: Callable | None = None
    read_tree: Callable[[], str] | None = None
    app_windows: Callable[[], int] | None = None
    run_stream: Callable | None = None
    min_confidence: float = MIN_CONFIDENCE
    timeouts: dict = field(default_factory=lambda: dict(EXPECT_TIMEOUT_S))
    log: Callable = print
    planner_calls: int = 0
    steps_run: int = 0

    def run(self, task: str, max_steps: int = 30, max_plans: int = 10,
            transcript=None) -> RunResult:
        tlog = Transcript(transcript)
        run = RunResult(status="max_steps", text=f"step limit {max_steps} reached")
        tlog.write(event="start", task=task, mode="plan", max_steps=max_steps, max_plans=max_plans,
                   min_confidence=self.min_confidence)
        note = "first look at the task"
        try:
            for n in range(1, max_plans + 1):
                if self.stopped():
                    run.status, run.text = "stopped", "stopped before observing"
                    break
                t0 = time.perf_counter()
                obs = self.observe()
                observe_ms = (time.perf_counter() - t0) * 1000
                d: PlanDecision = self.plan(task, obs, run.steps, note)
                self.planner_calls += d.calls
                run.latencies_ms.append(d.latency_ms)
                for k, v in d.usage.items():
                    run.usage[k] = run.usage.get(k, 0) + v
                tlog.write(event="plan", plan=n, obs=obs.summary(), observe_ms=round(observe_ms, 1),
                           planner={"ms": round(d.latency_ms, 1), "calls": d.calls, "usage": d.usage,
                                    "errors": d.errors},
                           steps=[{**_action_dict(s.action), "expect": s.expect.describe(),
                                   **({"stream": s.stream.describe()} if s.stream else {})} for s in d.steps],
                           note=note)
                self.log(f"plan {n} ({d.latency_ms:.0f} ms, {len(d.steps)} steps; asked because: {note})")
                end, note = self._carry_out(n, d.steps, run, tlog, max_steps)
                if end is not None:
                    run.status, run.text = end
                    break
            else:
                run.status, run.text = "max_plans", f"plan limit {max_plans} reached"
            tlog.write(event="end", status=run.status, text=run.text, steps=len(run.steps), usage=run.usage,
                       planner_calls=self.planner_calls, executed_steps=self.steps_run)
        finally:
            tlog.close()
        return run

    def _carry_out(self, n: int, steps: list[PlanStep], run: RunResult, tlog, max_steps: int):
        """Run one plan. Returns ((status, text) to end the run, or None; the note for the planner)."""
        windows0 = self.app_windows() if self.app_windows else None
        last = None  # the frame each check ended on: later changes not explained by a step show against it
        for i, ps in enumerate(steps, 1):
            a = ps.action
            rec: dict = {"event": "step", "plan": n, "step": i, "action": _action_dict(a), "expect": ps.expect.describe()}
            if self.stopped():
                tlog.write(**rec, result={"ok": False, "detail": "stopped"})
                return ("stopped", "stopped during a plan"), ""
            if a.kind in ("done", "ask"):
                run.steps.append(Step(a, "end"))
                tlog.write(**rec, result={"ok": True, "detail": "end"})
                return (a.kind, a.text or ""), ""
            if len(run.steps) >= max_steps:
                return ("max_steps", f"step limit {max_steps} reached"), ""
            why = local_risk(a) or ("planner marked risky" if a.risky else None)
            if why and i > 1:
                tlog.write(**rec, result={"ok": False, "detail": "paused before risky step"})
                return None, (f"paused before the risky step {i} ({describe(a)}; {why}): steps 1-{i - 1} of the "
                              f"plan are done. Check the screen; if it is right, give that step again as the first "
                              f"step of the next plan (followed by the rest of the plan, and `done` if its check proves the "
                              f"goal) and the user will be asked to confirm it.")
            if ps.stream is not None:
                back = self._stream_step(i, ps, rec, run, tlog)
                if back is not None:
                    return back
                last = self.stream.latest() if self.stream is not None else None
                continue
            # A change since the last check that no step explains (a late dialog, an error).
            frame = self.stream.latest() if self.stream is not None else None
            if last is not None and frame is not None and frame.seq != last.seq:
                share = _changed(last.pixels, frame.pixels) / max(1, last.pixels[::SAMPLE, ::SAMPLE].shape[0]
                                                                   * last.pixels[::SAMPLE, ::SAMPLE].shape[1])
                if share > UNEXPLAINED_SHARE:
                    tlog.write(**rec, result={"ok": False, "detail": f"unexplained change {share:.0%}"})
                    return None, (f"before step {i} {share:.0%} of the window changed with no step causing it "
                                  f"(a dialog, an error or a new page?); steps 1-{i - 1} are done.")
            # Resolve on the newest frame.
            t = time.perf_counter()
            if a.target or a.to_target:
                if frame is None or self.resolve is None:
                    a2, fail, rl = a, "no frame or no engine to locate the target", {}
                else:
                    a2, fail, rl = resolve_targets(a, SimpleNamespace(frame=frame), self.resolve, self.min_confidence)
                rec["resolve"] = rl
            else:
                a2, fail = a, None
            rec["resolve_ms"] = round((time.perf_counter() - t) * 1000, 1)
            if fail:
                fail = fail.replace("below", "below the engine's confident level")
                run.steps.append(Step(a, fail))
                tlog.write(**rec, result={"ok": False, "detail": fail})
                self.log(f"  step {i}: {describe(a)} -> {fail}")
                return None, f"step {i} could not be placed: {fail}; steps 1-{i - 1} are done."
            # Execute.
            base = self.stream.latest() if self.stream is not None else None
            t = time.perf_counter()
            try:
                out = self.execute(a2)
                ok, detail = _result(out)
                if isinstance(out, dict) and out.get("click"):
                    rec["click"] = out["click"]  # an element click: sent as a point or through the element, and why
            except Exception as e:  # noqa: BLE001 - keep the transcript
                ok, detail = False, f"{type(e).__name__}: {e}"
            rec["execute_ms"] = round((time.perf_counter() - t) * 1000, 1)
            self.steps_run += 1
            if not ok:
                run.steps.append(Step(a2, f"failed: {detail}"))
                tlog.write(**rec, result={"ok": False, "detail": detail})
                self.log(f"  step {i}: {describe(a)} -> failed: {detail}")
                if self.stopped():
                    return ("stopped", f"stopped: {detail}"), ""
                return None, f"step {i} ({describe(a)}) failed: {detail}; steps 1-{i - 1} are done."
            # Check.
            if base is not None:
                er = wait_expect(self.stream, base, ps, a2.point, self.read_tree, self.stopped, self.timeouts)
            else:
                er = ExpectResult(ps.expect.kind == "none", 0.0, detail="no stream")
            rec.update(expect_ms=round(er.ms, 1), frames=er.frames, tree_reads=er.tree_reads, tree_ms=er.tree_ms)
            if er.ok and windows0 is not None and ps.expect.kind != "screen_change":
                w = self.app_windows()
                if w > windows0:
                    er.unexplained = f"the app opened a new window ({windows0} -> {w})"
            result = "ok" if er.ok else "failed"
            text = f"{result}: {er.detail}" + (f"; but {er.unexplained}" if er.unexplained else "")
            run.steps.append(Step(a2, text))
            rec["result"] = {"ok": er.ok and not er.unexplained, "detail": text}
            tlog.write(**rec)
            self.log(f"  step {i}: {describe(a)} -> {text} (resolve {rec['resolve_ms']:.0f} ms, execute "
                     f"{rec['execute_ms']:.0f} ms, check {er.ms:.0f} ms)")
            if self.stopped():
                return ("stopped", "stopped during a plan"), ""
            if not er.ok:
                return None, f"after step {i} ({describe(a)}) the check failed: {er.detail}; steps 1-{i - 1} are done."
            if er.unexplained:
                return None, f"after step {i} ({describe(a)}) {er.unexplained}: look at the screen."
            last = self.stream.latest() if self.stream is not None else None
        return None, f"the plan is finished: all {len(steps)} steps ran and their checks held. Is the task done?"


    def _stream_step(self, i: int, ps: PlanStep, rec: dict, run: RunResult, tlog):
        """Run a stream step. Returns None to go on with the plan, else what ``_carry_out`` returns."""
        spec, a = ps.stream, ps.action
        rec["stream"] = spec.describe()
        if self.run_stream is None:
            run.steps.append(Step(a, "failed: stream steps are not available in this run"))
            tlog.write(**rec, result={"ok": False, "detail": "no stream runner"})
            return None, f"step {i} is a stream step and this run cannot carry those out; use ordinary steps."
        self.log(f"  step {i}: {spec.describe()}")
        t = time.perf_counter()
        try:
            r = self.run_stream(spec, a)
            status, text, extra = r.status, r.summary(), r.to_dict()
        except Exception as e:  # noqa: BLE001 - keep the transcript
            status, text, extra = "error", f"{type(e).__name__}: {e}", {}
        rec["execute_ms"] = round((time.perf_counter() - t) * 1000, 1)
        self.steps_run += 1
        ok = status == "ok"
        text = f"{'ok' if ok else 'failed'}: stream {spec.mode}: {text}"
        run.steps.append(Step(a, text))
        tlog.write(**rec, stream_result=extra, result={"ok": ok, "detail": text})
        self.log(f"  step {i}: -> {text}")
        if status == "stopped" or self.stopped():
            return ("stopped", f"stopped during a stream step: {text}"), ""
        if ok:
            return None
        return None, f"step {i} ({spec.describe()}) did not finish: {text}; steps 1-{i - 1} are done. Look at the screen."
