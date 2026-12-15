"""Stream steps: within a task, the fast model watches the live screen and acts the moment its
target is there.

A plan may hold a :class:`~openskydive.planner.plan.StreamSpec` (words only). This module carries
it out on the reaction loop (:class:`~openskydive.loop.core.ClickLoop`): the same frame intake,
change gate, stale-frame rule, relook after a click without effect and telemetry as
``openskydive run click``. The only additions are

* a *watcher* in the engine's seat: on each frame the loop picks, it asks the fast model for each
  description in turn (the target, then ``also``, then ``until``) and answers with the first that
  is on the frame, or ``None`` when none is, so the loop clicks nothing;
* :class:`Presence`: how "on the frame" is decided from the model's own evidence (see there);
* a monitor that ends the step: the click took effect (``when``), enough clicks took effect or
  ``until`` showed up (``while``), the time limit, a stop by the user, or a window that is not
  the scoped app's where the click would land.

A click "took effect" when, after it was sent, the screen changed around the clicked point
(generic differencing from the loop's change gate; nothing knows what the page draws there).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from openskydive.streams import now_ns

from .core import ClickLoop, cycle_records

# Screen points around a click that count as "at the click" for its effect.
NEAR_PT = 60.0
POLL_S = 0.005


@dataclass
class Seen:
    """One description looked for on one frame."""

    description: str
    present: bool
    point: Any  # engine Point (frame pixels) or None
    evidence: dict
    ms: float


@dataclass
class Presence:
    """Is the thing a description names on this frame? The model has to say yes twice.

    The pointer head alone cannot say: its scores are a softmax over the image, so some place
    always wins, and no cut on them holds from one kind of page to another (measured on 596
    frame/description pairs: benchmarks/stream/results/presence.md). Two answers of the same model
    are used instead, each the difference of its "Yes" and "No" logits, taken as yes when positive
    (no tuned threshold):

    1. on the whole frame, in the pass that locates the point: ``question`` ("is it visible?").
       The image goes through the model once; each description and its question cost a few text
       tokens, so several descriptions are asked of a frame together;
    2. only if 1 says yes: on a small crop at native resolution around the located point
       (``verify_side`` pixels), ``verify`` ("does this image show it?"). This is what rejects a
       look-alike: asked about the whole frame the model often says a green circle is visible
       when only a green square and a blue circle are.

    Measured on recorded stills (benchmarks/stream/results/presence.md), with the wordings the
    stills were recorded for: nothing absent passed both (0 of 396); on the canvas task page
    everything present did (44 of 44); on ordinary web controls a third of what was there did not
    (55 of 156). The rule is NOT stable under paraphrase: on the same canvas stills "the green
    dot" was called present on 31 of 32 frames without one, "the blue OK button" on 41 of 44,
    "the blue Start button" on 46 of 52, while "a green circle", "the OK button of a dialog" and
    "the button labelled Start" had none. So whether a stream step acts on what is not there
    depends on the words it was given, and nothing here can tell a good wording from a bad one
    before the fact; the effect check and the step's limits are what bound the damage.

    An engine without ``look_many`` (the PyTorch engine, a scripted test engine) falls back to its
    confidence: present when ``confidence >= min_confidence``.
    """

    engine: Any
    min_yes: float = 0.0
    min_verify: float = 0.0
    verify_side: int = 224
    min_confidence: float = 0.10
    question: str = "Is {q} visible in this screenshot? Answer Yes or No."
    verify: str = "Does this image show {q}? Answer Yes or No."

    def look(self, pixels, description: str) -> Seen:
        return self.look_all(pixels, [description])[0]

    def look_all(self, pixels, descriptions: list[str]) -> list[Seen]:
        """Each description looked for on one frame, in order. Descriptions after the first one
        found are not verified (the caller acts on the first)."""
        t0 = time.perf_counter()
        out: list[Seen] = []
        if not hasattr(self.engine, "look_many"):
            for d in descriptions:
                t0 = time.perf_counter()
                pt = self.engine.locate(pixels, d)
                ev = {"confidence": None if pt is None else round(float(pt.confidence), 3)}
                out.append(Seen(d, pt is not None and pt.confidence >= self.min_confidence, pt, ev,
                                (time.perf_counter() - t0) * 1e3))
                if out[-1].present:
                    break
            return out
        from .crop import _span

        looks = self.engine.look_many(pixels, [(d, self.question.format(q=d)) for d in descriptions])
        ms = (time.perf_counter() - t0) * 1e3 / len(looks)
        h, w = pixels.shape[:2]
        found = False
        for d, a in zip(descriptions, looks):
            ev = {"yes": round(float(a.yes), 3), "confidence": round(float(a.point.confidence), 3)}
            present = False
            if not found and a.yes >= self.min_yes:
                t1 = time.perf_counter()
                x0, x1 = _span(int(a.point.x), int(a.point.x), self.verify_side, w)
                y0, y1 = _span(int(a.point.y), int(a.point.y), self.verify_side, h)
                v = self.engine.look_many(pixels[y0:y1, x0:x1], [(d, self.verify.format(q=d))])[0]
                ev["verify"], ev["verify_ms"] = round(float(v.yes), 3), round((time.perf_counter() - t1) * 1e3, 1)
                present = found = v.yes >= self.min_verify
            out.append(Seen(d, present, a.point, ev, ms + ev.get("verify_ms", 0.0)))
        return out


class Watcher:
    """Sits where the loop expects a click engine. ``locate`` answers with the point of the first
    description that is on the frame, or None. ``calls`` has one record per ``locate``."""

    name = "stream-watcher"

    def __init__(self, presence: Presence, target: str, also: tuple[str, ...] = (), until: str | None = None):
        self.presence = presence
        # The end condition first: once it is on the frame the step is over, whatever else the
        # model still takes for the target (seen live: a look-alike the step may not click kept
        # being found, and the end condition behind it was never asked about).
        self.order = ([("until", until)] if until else []) + [("target", target)] + [("also", d) for d in also]
        self.calls: list[dict] = []
        self.over = threading.Event()  # set: the step has ended, answer nothing more
        self.until_seen = False
        # The loop sizes its relook crop from the engine's input.
        self.side = int(getattr(presence.engine, "side", 448))
        self.token_px = getattr(presence.engine, "token_px", 28)

    def locate(self, pixels, instruction=None):
        rec: dict = {"looks": [], "label": None, "description": None}
        self.calls.append(rec)
        if self.over.is_set():
            return None
        seen = self.presence.look_all(pixels, [d for _, d in self.order])
        rec["looks"] = [{"for": s.description, "present": s.present, "ms": round(s.ms, 1), **s.evidence} for s in seen]
        for (label, desc), s in zip(self.order, seen):
            if not s.present:
                continue
            rec["label"], rec["description"] = label, desc
            if label == "until":
                self.until_seen = True
                self.over.set()
                return None
            return s.point
        return None


@dataclass
class StreamResult:
    status: str  # ok | timeout | stopped | blocked | error
    ended_by: str  # effect | until | count | seconds | stopped | window_guard | loop_error
    seconds: float
    clicks: dict = field(default_factory=dict)  # description -> clicks sent
    effective: dict = field(default_factory=dict)  # description -> clicks after which the screen changed there
    cycles: int = 0
    absent: int = 0
    detail: str = ""
    refused: int = 0  # clicks not sent because of where they would have landed
    reaction_ms: dict = field(default_factory=dict)  # frame received -> click sent, over the clicks
    telemetry: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def summary(self) -> str:
        n = sum(self.clicks.values())
        per = "; ".join(f"{self.effective.get(d, 0)} of {c} clicks on {d!r} took effect" for d, c in self.clicks.items())
        return (f"{self.ended_by} after {self.seconds:.1f} s: {n} click{'s' if n != 1 else ''}"
                + (f" ({per})" if per else "")
                + (f"; {self.refused} not sent (on the window's own buttons)" if self.refused else "")
                + (f"; {self.detail}" if self.detail else ""))

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "telemetry"}


# The corner of a macOS window that holds its close, minimise and zoom buttons (points from the
# window's top-left). A stream step never clicks there: the fast model looks at the whole window,
# and asked for "a green circle" it finds the zoom button (seen live: one such click put the window
# in full screen and ended the run). A fixed corner, not a reading of the window's real buttons:
# it does not cover toolbars, tabs or anything else that belongs to the app rather than the page.
WINDOW_BUTTONS_PT = (84.0, 44.0)


def window_buttons(region: Callable[[], tuple]) -> Callable[[tuple], str | None]:
    """A ``refuse`` for :func:`run_stream_step`: no clicks on the buttons of the window at ``region()``."""
    def refuse(point):
        x, y, _, _ = region()
        if 0 <= point[0] - x <= WINDOW_BUTTONS_PT[0] and 0 <= point[1] - y <= WINDOW_BUTTONS_PT[1]:
            return "window_buttons"
        return None
    return refuse


def _near(bbox, px: float, py: float, r: float) -> bool:
    return bbox is not None and bbox[0] <= px + r and bbox[2] >= px - r and bbox[1] <= py + r and bbox[3] >= py - r


def run_stream_step(spec, *, stream, executor, presence: Presence, stopped: Callable[[], bool] | None = None,
                    place_check: Callable[[list], str | None] | None = None,
                    refuse: Callable[[tuple], str | None] | None = None, mousedowns: list | None = None,
                    log: Callable[[str], None] | None = None, clock: Callable[[], int] = now_ns,
                    **loop_options) -> StreamResult:
    """Carry out one stream step; returns when it has ended and the executor is idle again.

    ``place_check`` failing ends the step (the window is not where it was). ``refuse`` names a
    reason not to click at one screen point; that click is dropped and the step goes on.
    """
    stopped = stopped or (lambda: False)
    watcher = Watcher(presence, spec.target, tuple(spec.also), spec.until if spec.mode == "while" else None)
    blocked: list[str] = []
    refused: list[str] = []

    def veto(p):
        if watcher.over.is_set():
            return "step_ended"
        bad = place_check([p.point()]) if place_check is not None else None
        if bad is not None:
            blocked.append(bad)
            watcher.over.set()
            return "window_guard"
        no = refuse(p.point()) if refuse is not None else None
        if no is not None:
            refused.append(no)
        return no

    sent0 = len(executor.sent)
    t0 = clock()
    loop = ClickLoop(stream, watcher, executor, spec.target, veto=veto, log=log, clock=clock, **loop_options).start()
    labels: dict[int, tuple[str, str, float, float, float]] = {}  # index in sent -> label, description, px, py, radius
    effective: set[int] = set()
    scanned = 0  # frames of loop.frames already taken into `changes`
    changes: list[tuple[int, Any]] = []  # (arrival, changed box) of recent frames that differ
    ended, status = "seconds", "timeout" if spec.mode == "when" else "ok"
    try:
        while True:
            sent = executor.sent[sent0:]
            cycles = list(loop.report.cycles)
            for i, s in enumerate(sent):
                if i in labels:
                    continue
                c = next((c for c in reversed(cycles) if c.frame_seq == s["frame_seq"] and c.verdict == "pending"
                          and c.decided_ns <= s["sent_ns"]), None)
                call = watcher.calls[c.n] if c is not None and c.n < len(watcher.calls) else {}
                scale = 1.0
                f = stream.latest()
                if f is not None:
                    scale = f.scale[0]
                labels[i] = (call.get("label") or "target", call.get("description") or spec.target,
                             c.px if c else 0.0, c.py if c else 0.0, NEAR_PT * scale)
            frames = loop.frames
            changes += [(fr["arrival_ns"], fr["bbox"]) for fr in frames[scanned:len(frames)] if fr["changed"]]
            scanned = len(frames)
            # A click is listed as sent only once it is acknowledged; the frame showing its effect
            # usually arrived before that, so every recent change is checked against it.
            for i, s in enumerate(sent):
                if i in effective or i not in labels:
                    continue
                before = sent[i + 1]["sent_ns"] if i + 1 < len(sent) else None
                if any(t >= s["sent_ns"] and (before is None or t < before) and _near(bbox, *labels[i][2:])
                       for t, bbox in changes):
                    effective.add(i)
            if len(sent) > 1:  # changes from before the last-but-one click can no longer matter
                changes = [c for c in changes if c[0] >= sent[-2]["sent_ns"]]
            on_target = sum(1 for i in effective if labels[i][0] == "target")
            if loop.error is not None:
                ended, status = "loop_error", "error"
            elif blocked:
                ended, status = "window_guard", "blocked"
            elif stopped() or not executor.running:
                ended, status = "stopped", "stopped"
            elif spec.mode == "when" and on_target >= 1:
                ended, status = "effect", "ok"
            elif watcher.until_seen:
                ended, status = "until", "ok"
            elif spec.mode == "while" and spec.count and on_target >= spec.count:
                ended, status = "count", "ok"
            elif (clock() - t0) / 1e9 >= spec.seconds:
                # A `while` with an end condition that never came did not finish its work.
                if spec.mode == "while" and (spec.until or spec.count):
                    status = "timeout"
            else:
                time.sleep(POLL_S)
                continue
            break
    finally:
        watcher.over.set()
        loop.stop("step_ended")
        loop.join(5)
        end = time.monotonic() + 1.0
        while (executor.in_flight or executor.has_pending) and time.monotonic() < end:
            time.sleep(POLL_S)
    sent = executor.sent[sent0:]
    recs = cycle_records(loop.report.cycles, sent, mousedowns)
    for r, call in zip(recs, watcher.calls):
        r["looks"], r["for"] = call["looks"], call["description"]
    res = StreamResult(status, ended, round((clock() - t0) / 1e9, 2), cycles=len(recs),
                       absent=sum(1 for r in recs if r["verdict"] == "absent"), refused=len(refused), telemetry=recs)
    for i in range(len(sent)):
        d = labels[i][1] if i in labels else spec.target
        res.clicks[d] = res.clicks.get(d, 0) + 1
        res.effective[d] = res.effective.get(d, 0) + (i in effective)
    react = sorted((r["marks_ns"]["action_sent"] - r["marks_ns"]["frame_received"]) / 1e6 for r in recs if r["clicked"])
    if react:
        res.reaction_ms = {"n": len(react), "median": round(react[len(react) // 2], 1), "max": round(react[-1], 1)}
    if blocked:
        res.detail = blocked[0]
    elif loop.error is not None:
        res.detail = repr(loop.error)
    elif status == "timeout" and spec.mode == "when":
        res.detail = (f"{spec.target!r} was not seen on screen" if not sent else
                      f"{spec.target!r} was clicked but the screen did not change there")
    elif status == "timeout":
        res.detail = "the end condition was not reached"
    return res
