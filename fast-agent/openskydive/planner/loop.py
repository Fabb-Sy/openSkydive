"""The step loop: observe, plan, resolve, execute, feed the result back, repeat.

The caller supplies every side effect:

- ``observe() -> Observation`` (e.g. :class:`~openskydive.planner.observe.DriverObserver`);
- ``plan(task, obs, history) -> Decision`` (a :class:`~openskydive.planner.planner.Planner`);
- ``execute(action) -> result``: runs one action. The result may be None (success), a bool, a
  ``str`` (success with detail), a dict ``{"ok": bool, "detail": str}`` or any object with
  ``ok``/``detail`` attributes. It must not raise for an ordinary failure; an exception is
  recorded as a failure and the loop goes on. A risky action is passed like any other: the
  executor is the one that asks the user, and reports ``ok=False, detail="declined"`` if not.
- ``resolve(pixels, description) -> point or None``: the seam to the fast click engine. The
  point is in frame pixels (an object with ``x``, ``y``, ``confidence``, e.g.
  ``engines.base.Point``, or an ``(x, y)`` / ``(x, y, confidence)`` tuple).
- ``should_stop() -> bool``: checked before each observation and again before each execution
  (planning takes seconds). For an executor epoch use ``lambda: executor.epoch != start``.

The observation and the action never overlap: the driver is serial.
"""

from __future__ import annotations

import dataclasses
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from openskydive.actions import Action

from .observe import Observation
from .planner import Decision, Step, describe

Resolver = Callable[[Any, str], Any]
REPEAT_LIMIT = 3


@dataclass
class RunResult:
    status: str  # "done" | "ask" | "stopped" | "max_steps"
    text: str  # done summary, the question, or why it stopped
    steps: list[Step] = field(default_factory=list)
    latencies_ms: list[float] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)


def _result(r: Any) -> tuple[bool, str]:
    if r is None:
        return True, ""
    if isinstance(r, bool):
        return r, ""
    if isinstance(r, str):
        return True, r
    if isinstance(r, dict):
        return bool(r.get("ok", True)), str(r.get("detail", ""))
    return bool(getattr(r, "ok", True)), str(getattr(r, "detail", ""))


def _point(p: Any) -> tuple[float, float, float] | None:
    if p is None:
        return None
    if isinstance(p, (tuple, list)):
        return (float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 1.0)
    return (float(p.x), float(p.y), float(getattr(p, "confidence", 1.0)))


def resolve_targets(action: Action, obs: Observation, resolve: Resolver | None,
                    min_confidence: float) -> tuple[Action, str | None, dict]:
    """Turn ``target``/``to_target`` into screen points. Returns (action, failure or None, log)."""
    log: dict = {}
    if resolve is None or obs.frame is None or not (action.target or action.to_target):
        return action, None, log
    updates = {}
    for desc_field, point_field in (("target", "point"), ("to_target", "to_point")):
        desc = getattr(action, desc_field)
        if not desc:
            continue
        t0 = time.perf_counter()
        p = _point(resolve(obs.frame.pixels, desc))
        log[desc_field] = {"ms": round((time.perf_counter() - t0) * 1000, 1),
                           "pixel": None if p is None else [round(p[0], 1), round(p[1], 1)],
                           "confidence": None if p is None else round(p[2], 3)}
        if p is None or p[2] < min_confidence:
            why = "nothing found" if p is None else f"confidence {p[2]:.2f} below {min_confidence:.2f}"
            return action, f"target not found ({why}): {desc!r}; describe it differently or use an element", log
        # Engine convention: pixel i spans [i, i+1); to_point takes pixel-centre coordinates.
        updates[point_field] = tuple(obs.frame.to_point(p[0] - 0.5, p[1] - 0.5))
    return dataclasses.replace(action, **updates), None, log


class Transcript:
    """JSONL, one object per line. Holds no key and no screenshot (sizes and hashes only)."""

    def __init__(self, path: str | Path | None):
        self._f = open(path, "a", encoding="utf-8") if path else None

    def write(self, **rec: Any) -> None:
        if self._f:
            rec.setdefault("t", round(time.time(), 3))
            self._f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            self._f.flush()

    def close(self) -> None:
        if self._f:
            self._f.close()


def _action_dict(a: Action) -> dict:
    return {k: v for k, v in dataclasses.asdict(a).items() if v not in (None, 0.0, "", False)}


def run_task(task: str, *, observe: Callable[[], Observation],
             plan: Callable[[str, Observation, list[Step]], Decision],
             execute: Callable[[Action], Any], resolve: Resolver | None = None,
             should_stop: Callable[[], bool] | None = None, max_steps: int = 20,
             min_confidence: float = 0.3, transcript: str | Path | None = None) -> RunResult:
    """Carry out ``task`` step by step until done, a question for the user, a stop, or the limit."""
    log = Transcript(transcript)
    run = RunResult(status="max_steps", text=f"step limit {max_steps} reached")
    log.write(event="start", task=task, max_steps=max_steps)
    last_key, repeats = None, 0
    stop = should_stop or (lambda: False)
    try:
        for i in range(1, max_steps + 1):
            if stop():
                run.status, run.text = "stopped", "stopped before observing"
                break
            t_obs = time.perf_counter()
            obs = observe()
            observe_ms = (time.perf_counter() - t_obs) * 1000
            d = plan(task, obs, run.steps)
            run.latencies_ms.append(d.latency_ms)
            for k, v in d.usage.items():
                run.usage[k] = run.usage.get(k, 0) + v
            action = d.action
            rec = {"event": "step", "step": i, "obs": obs.summary(), "observe_ms": round(observe_ms, 1),
                   "plan": {"ms": round(d.latency_ms, 1), "calls": d.calls, "usage": d.usage,
                            "errors": d.errors}}

            key = (describe(action), obs.fingerprint())
            repeats = repeats + 1 if key == last_key else 1
            last_key = key
            if repeats >= REPEAT_LIMIT and action.kind not in ("done", "ask"):
                rec["repeat"] = describe(action)
                action = Action(kind="ask", reason="repeated without effect",
                                text=f"I tried '{describe(action)}' {REPEAT_LIMIT} times and the screen did not "
                                     f"change. How should I continue?")
            rec["action"] = _action_dict(action)

            if action.kind in ("done", "ask"):
                run.steps.append(Step(action, "end"))
                run.status, run.text = action.kind, action.text or ""
                log.write(**rec)
                break

            action, failure, rlog = resolve_targets(action, obs, resolve, min_confidence)
            if rlog:
                rec["resolve"] = rlog
            if failure:
                run.steps.append(Step(action, failure))
                rec["result"] = {"ok": False, "detail": failure}
                log.write(**rec)
                continue
            if stop():
                run.status, run.text = "stopped", "stopped before executing"
                rec["result"] = {"ok": False, "detail": "stopped"}
                log.write(**rec)
                break
            t_ex = time.perf_counter()
            try:
                out = execute(action)
                ok, detail = _result(out)
                if isinstance(out, dict) and out.get("click"):
                    rec["click"] = out["click"]
            except Exception as e:  # an executor bug must not lose the transcript
                ok, detail = False, f"{type(e).__name__}: {e}"
            rec["execute_ms"] = round((time.perf_counter() - t_ex) * 1000, 1)
            run.steps.append(Step(action, "ok" + (f": {detail}" if detail else "") if ok else f"failed: {detail}"))
            rec["result"] = {"ok": ok, "detail": detail}
            log.write(**rec)
        log.write(event="end", status=run.status, text=run.text, steps=len(run.steps), usage=run.usage)
    finally:
        log.close()
    return run
