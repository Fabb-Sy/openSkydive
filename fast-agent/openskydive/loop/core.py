"""Frames in, model decisions out, clicks through the executor.

Two threads, nothing queued:

* **intake** reads the newest frame from the stream as soon as one exists, runs the change gate
  on it and keeps it as ``latest``. Frames it never saw (the stream moved on) and frames it saw
  but nobody decided on are counted as skipped.
* **decide** hands the newest eligible frame to the engine, turns its answer into a
  :class:`~openskydive.executor.Proposal` and gives it to the executor (non-blocking). While the
  engine runs, intake keeps going; the stop path is the executor's and never waits for either.

When is a frame eligible? A frame the engine has not seen, that the gate says changed, and that
arrived after the last click was acknowledged. Frames from before or during a click may still
show the old target: deciding on them would click a stale target a second time. If no such frame arrives
(the click changed nothing, or the frame showing its effect arrived while the click was still
in flight), the newest frame is used once the screen has been still for ``settle_s`` after the
click was acknowledged; the stream only delivers frames when the screen changes, so a frame
with no successor for longer than the capture latency still matches the screen, and the
proposal says so with ``valid_ns``. A frame already decided on is only asked again after
``retry_s`` of nothing happening (a deterministic model would repeat its answer).

A click that changed nothing (a miss, or a target that ignores it) is not repeated blindly. Once
the screen has been still for ``settle_s`` after it, the model gets a *different look* at the same
frame: a crop at native resolution around its own previous answer, shifted by half an image token
each further time so the token boundaries fall elsewhere. An answer within ``same_px`` of a point
already clicked without effect is not clicked again (verdict ``repeat_suppressed``); after
``max_looks`` such looks the loop falls back to the ``retry_s`` pace. Any content change resets
this. Crop size and shifts come from the engine's input size, not from anything on the screen.

An engine may answer ``None``: what it was asked for is not on this frame. Nothing is proposed
(verdict ``absent``) and the loop waits for the screen to change, as after any decision. ``veto``,
if given, sees every proposal just before it would go to the executor and may refuse it with a
reason (verdict ``vetoed:<reason>``); a stopped loop proposes nothing more (verdict ``stopped``).

The loop knows nothing about what is on the screen; the instruction is a sentence for the
engine.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from openskydive.executor import Executor, Proposal
from openskydive.streams import ChangeGate, now_ns
from openskydive.telemetry import CycleTimer

# A screen change reaches Python at most ~36 ms later (flip test, screen-stream notes:
# p95 33 ms, max 36 ms). A frame with no successor for this long still matches the screen.
CAPTURE_LATENCY_NS = 40_000_000


@dataclass
class Cycle:
    """One engine call."""

    n: int
    frame_seq: int
    capture_ns: int
    arrival_ns: int
    picked_ns: int
    reason: str  # changed | settled | retry
    skipped: list[int]  # frame seqs since the previous decision that the engine never saw
    gate_bbox: list[int] | None
    valid_ns: int | None = None
    decided_ns: int = 0
    px: float = 0.0
    py: float = 0.0
    confidence: float = 0.0
    point: list[float] | None = None
    verdict: str = ""
    error: str | None = None
    crop: dict | None = None  # which path the decision took (openskydive.loop.crop)


@dataclass
class LoopReport:
    cycles: list[Cycle] = field(default_factory=list)
    frames_read: int = 0
    frames_changed: int = 0
    frames_unread: int = 0  # sequence numbers the intake never saw
    stop_reason: str | None = None


class ClickLoop:
    def __init__(
        self,
        stream,
        engine,
        executor: Executor,
        instruction: str,
        gate: ChangeGate | None = None,
        settle_s: float = 0.045,
        retry_s: float = 1.0,
        clock: Callable[[], int] = now_ns,
        log: Callable[[str], None] | None = None,
        crop=None,
        same_px: float = 3.0,
        max_looks: int = 4,
        veto: Callable[[Proposal], str | None] | None = None,
    ):
        self.stream = stream
        self.engine = engine
        self.executor = executor
        self.instruction = instruction
        self.gate = gate or ChangeGate(threshold=0, step=4)
        self.settle_ns = int(settle_s * 1e9)
        self.retry_ns = int(retry_s * 1e9)
        self.clock = clock
        self.log = log or (lambda s: None)
        self.crop = crop  # a CropPolicy, or None for the whole frame
        self.same_px = same_px
        self.max_looks = max_looks
        self.veto = veto
        self._last_answer = None  # (x, y) frame pixels of the last proposal the executor took
        self._failed: list[tuple[float, float]] = []  # clicked without any screen change since
        self._failed_change = -1  # _latest_changed_seq when _failed was last extended
        self._looks = 0  # different looks taken on the current unchanged screen
        self._ref = None  # pixels of the frame the previous decision was made on
        self.report = LoopReport()
        self.frames: list[dict] = []  # per frame read: seq, arrival, changed, bbox
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._latest = None  # newest frame read
        self._latest_bbox = None
        self._latest_changed_seq = -1  # newest frame the gate said differs
        self._latest_changed_ns = 0  # its arrival: the last time the content changed
        self._decided_seq = -1
        self._decided_change = -1  # _latest_changed_seq when the last decision was made
        self._decided_ns = 0
        self._last_read_seq = 0
        self._unseen: list[int] = []  # read since the last decision, not decided on
        self._threads: list[threading.Thread] = []
        self.error: BaseException | None = None

    # -- control --------------------------------------------------------------------

    def start(self) -> "ClickLoop":
        for name, fn in (("intake", self._intake), ("decide", self._decide)):
            t = threading.Thread(target=self._guarded(fn), name=f"loop-{name}", daemon=True)
            t.start()
            self._threads.append(t)
        return self

    def stop(self, reason: str = "requested") -> None:
        if not self._stop.is_set():
            self.report.stop_reason = self.report.stop_reason or reason
            self._stop.set()
        with self._cond:
            self._cond.notify_all()

    def join(self, timeout: float | None = None) -> LoopReport:
        for t in self._threads:
            t.join(timeout)
        return self.report

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def _guarded(self, fn):
        def run():
            try:
                fn()
            except BaseException as e:  # noqa: BLE001 - a crashed thread ends the run
                self.error = e
                self.executor.stop("loop_error", repr(e))
                self.stop("loop_error")
        return run

    # -- intake ---------------------------------------------------------------------

    def _intake(self) -> None:
        while not self._stop.is_set():
            if not self.executor.running:
                self.stop("executor_stopped")
                return
            f = self.stream.wait_newer(self._last_read_seq, timeout=0.02)
            if f is None:
                with self._cond:
                    self._cond.notify_all()  # lets "decide" re-check its settle timer
                continue
            unread = list(range(self._last_read_seq + 1, f.seq))
            self._last_read_seq = f.seq
            ch = self.gate.update(f.pixels)
            self.frames.append({"seq": f.seq, "capture_ns": f.capture_ns, "arrival_ns": f.arrival_ns,
                                "read_ns": f.read_ns, "changed": ch.changed,
                                "bbox": list(ch.bbox) if ch.bbox else None, "unread": len(unread)})
            with self._cond:
                self.report.frames_read += 1
                self.report.frames_unread += len(unread)
                self._unseen += unread
                if self._latest is not None and self._latest.seq != self._decided_seq:
                    self._unseen.append(self._latest.seq)
                self._latest = f
                self._latest_bbox = ch.bbox
                if ch.changed:
                    self.report.frames_changed += 1
                    self._latest_changed_seq = f.seq
                    self._latest_changed_ns = f.arrival_ns
                self._cond.notify_all()

    # -- decide ---------------------------------------------------------------------

    def _relook(self, pixels):
        """A different look after a click that changed nothing: the engine on a native-resolution
        crop around its last answer (that answer is recorded as failed). Called without the lock."""
        from .crop import Answer, _span

        with self._cond:
            if self._last_answer is not None and self._last_answer not in self._failed:
                self._failed.append(self._last_answer)
            self._failed_change = self._latest_changed_seq
            k = self._looks
            self._looks += 1
            cx, cy = self._failed[-1] if self._failed else (pixels.shape[1] / 2, pixels.shape[0] / 2)
        h, w = pixels.shape[:2]
        side = int(getattr(self.engine, "side", 448))  # the engine's own input size: no downscaling
        unit = getattr(self.engine, "token_px", 28) / 2  # half an image token (crop is at native resolution)
        dx, dy = ((0, 0), (1, 1), (-1, -1), (1, -1), (-1, 1))[k % 5]
        x0, x1 = _span(int(cx + dx * unit), int(cx + dx * unit), side, w)
        y0, y1 = _span(int(cy + dy * unit), int(cy + dy * unit), side, h)
        info = {"path": "relook", "look": k, "rect": [x0, y0, x1, y1], "failed": [list(p) for p in self._failed]}
        pt = self.engine.locate(pixels[y0:y1, x0:x1], self.instruction)
        if pt is None:  # not there on a closer look
            return None, info
        return Answer(pt.x + x0, pt.y + y0, float(pt.confidence)), info

    def _pick(self):
        """The frame to decide on now, with why and its valid time; None to keep waiting.
        Called with the lock held."""
        f = self._latest
        if f is None or not self.executor.running or self.executor.in_flight:
            return None
        now = self.clock()
        acked = self.executor.last_acked_ns
        # "New" means new content: identical frames get new sequence numbers but show nothing new.
        fresh = self._latest_changed_seq != self._decided_change
        if fresh and (acked is None or f.arrival_ns >= acked):
            return f, "changed", None
        # Nothing new since the last click (or only frames from while it was in flight): wait until
        # the screen has been still long enough that the newest frame is known to be current.
        if acked is not None and now - acked < self.settle_ns:
            return None
        # Still since the last *content* change: identical frames keep arriving whenever anything
        # else on the display moves (measured: ~58 fps from a page's animation outside the capture),
        # so the newest frame's arrival says nothing about stillness.
        if now - self._latest_changed_ns < CAPTURE_LATENCY_NS:
            return None
        valid = now - CAPTURE_LATENCY_NS
        if fresh:
            return f, "settled", valid
        # The last click changed nothing: look again, differently, after the settle time.
        sent = self.executor.last_sent_ns
        clicked_since = sent is not None and sent > self._decided_ns
        # Only once our last proposal has been sent or dropped (it may be the very click that is
        # about to change the screen), and settle_s after our last decision as well.
        if ((clicked_since or self._failed) and self._latest_changed_ns < (sent or 0) and self._looks < self.max_looks
                and not self.executor.has_pending and now - self._decided_ns >= self.settle_ns):
            return f, "relook", valid
        if now - max(self._decided_ns, acked or 0) >= self.retry_ns:
            return f, "retry", valid
        return None

    def _decide(self) -> None:
        while not self._stop.is_set():
            with self._cond:
                picked = self._pick()
                if picked is None:
                    self._cond.wait(0.01)
                    continue
                f, reason, valid = picked
                skipped = sorted(s for s in set(self._unseen) if s != f.seq)
                self._unseen = []
                self._decided_seq = f.seq
                self._decided_change = self._latest_changed_seq
                bbox = self._latest_bbox if f is self._latest else None
                epoch = self.executor.epoch
            c = Cycle(n=len(self.report.cycles), frame_seq=f.seq, capture_ns=f.capture_ns, arrival_ns=f.arrival_ns,
                      picked_ns=self.clock(), reason=reason, skipped=skipped,
                      gate_bbox=list(bbox) if bbox else None, valid_ns=valid)
            try:
                if reason == "relook":
                    pt, c.crop = self._relook(f.pixels)
                elif self.crop is None:
                    pt = self.engine.locate(f.pixels, self.instruction)
                else:
                    pt, c.crop = self.crop.decide(self.engine, f.pixels, self._ref, self.instruction)
                self._ref = f.pixels
            except Exception as e:  # noqa: BLE001 - an engine failure ends the run
                c.decided_ns, c.error, c.verdict = self.clock(), repr(e), "engine_error"
                self.report.cycles.append(c)
                raise
            c.decided_ns = self.clock()
            with self._cond:
                self._decided_ns = c.decided_ns
            if pt is None:  # the engine says its target is not on this frame
                c.verdict = "absent"
                self.report.cycles.append(c)
                self.log(f"cycle {c.n} seq {f.seq} {reason} engine {(c.decided_ns - c.picked_ns) / 1e6:.0f} ms -> absent")
                continue
            # Point is continuous (pixel i spans [i, i+1)); proposals name a pixel by its centre.
            c.px, c.py, c.confidence = pt.x - 0.5, pt.y - 0.5, float(pt.confidence)
            p = Proposal.from_frame(f, c.px, c.py, c.confidence, epoch, valid_ns=valid)
            c.point = list(p.point())
            with self._cond:
                if self._latest_changed_seq != self._failed_change:
                    self._failed, self._looks = [], 0  # the screen changed: old failures say nothing
                repeat = any(abs(pt.x - x) <= self.same_px and abs(pt.y - y) <= self.same_px for x, y in self._failed)
            why = self.veto(p) if self.veto is not None and not repeat else None
            if repeat:
                c.verdict = "repeat_suppressed"
            elif self._stop.is_set() and self.executor.running:  # stopped on its own: the executor goes on
                c.verdict = "stopped"
            elif why:
                c.verdict = f"vetoed:{why}"
            else:
                c.verdict = self.executor.propose(p)
                if c.verdict == "pending":
                    self._last_answer = (pt.x, pt.y)
            self.report.cycles.append(c)
            self.log(f"cycle {c.n} seq {f.seq} {reason} conf {c.confidence:.2f} "
                     f"engine {(c.decided_ns - c.picked_ns) / 1e6:.0f} ms -> {c.verdict}")


# ---- telemetry ---------------------------------------------------------------------

def cycle_records(cycles: list[Cycle], sent: list[dict], mousedowns: list[int] | None = None) -> list[dict]:
    """One telemetry record per engine call, with the executor's click times joined in.

    ``sent`` is ``Executor.sent``; a click belongs to the latest cycle on the same frame and epoch
    decided before it was sent. ``mousedowns`` are times our own left-button-down events were
    seen by the input tap; each click gets the first one between its send and its ack.
    """
    by_cycle: dict[int, dict] = {}
    for s in sent:
        best = None
        for c in cycles:
            if c.frame_seq == s["frame_seq"] and c.verdict == "pending" and c.decided_ns <= s["sent_ns"]:
                best = c
        if best is not None:
            by_cycle[best.n] = s
    downs = sorted(mousedowns or [])
    out = []
    for c in cycles:
        t = CycleTimer(cycle=c.n)
        t.mark("frame_captured", c.capture_ns)
        t.mark("frame_received", c.arrival_ns)
        t.mark("decision_made", c.decided_ns)
        s = by_cycle.get(c.n)
        down = None
        if s is not None:
            t.mark("action_sent", s["sent_ns"])
            t.mark("action_acked", s["acked_ns"])
            down = next((d for d in downs if s["sent_ns"] <= d <= s["acked_ns"]), None)
        rec = t.record()
        d = rec["durations_ms"]
        ms = lambda a, b: None if a is None or b is None else (b - a) / 1e6  # noqa: E731
        d["frame_received->engine_start"] = ms(c.arrival_ns, c.picked_ns)
        d["engine_start->decision_made"] = ms(c.picked_ns, c.decided_ns)
        d["action_sent->mousedown"] = ms(s["sent_ns"], down) if s else None
        d["frame_received->mousedown"] = ms(c.arrival_ns, down) if s else None
        rec.update(frame_seq=c.frame_seq, reason=c.reason, confidence=c.confidence, verdict=c.verdict,
                   clicked=s is not None, px=c.px, py=c.py, point=c.point, skipped=c.skipped,
                   skipped_n=len(c.skipped), gate_bbox=c.gate_bbox, valid_ns=c.valid_ns,
                   picked_ns=c.picked_ns, mousedown_ns=down, error=c.error, crop=c.crop)
        out.append(rec)
    return out


def write_jsonl(path: str | Path, records: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, separators=(",", ":"), default=str) + "\n")
