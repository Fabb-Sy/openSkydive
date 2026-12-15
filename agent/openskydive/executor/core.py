"""Proposal in, click out: the executor and its safety rules.

An engine looks at a frame and *proposes* a click at a pixel of that frame. The executor is
the only component that touches the desktop driver. It converts the proposal to a global
screen point with the frame's own metadata, checks the rules, and sends the click.

The driver is strictly serial (about 100 ms per click, ``busy`` to a second caller). The
executor therefore holds at most one pending proposal: a newer proposal replaces the pending
one (the older is counted as ``superseded``), nothing is queued. When the driver is free and
the rate limit allows, the pending proposal is sent, unless its frame arrived before the
previous click was acknowledged: such a frame cannot show that click's effect, so acting on
it risks clicking the same target twice (dropped as ``frame_before_last_click``).

Times are ``CLOCK_UPTIME_RAW`` nanoseconds, the clock of frame timestamps
(:func:`openskydive.streams.now_ns`).
"""

from __future__ import annotations

import json
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Protocol

from openskydive.actions import Action
from openskydive.streams.screen import now_ns, pixel_to_point
from openskydive.telemetry import CycleTimer


@dataclass(frozen=True)
class Proposal:
    """One proposed click, as an engine emits it.

    ``(px, py)`` is a pixel position in the frame (integer = that pixel's centre).
    ``region`` and ``scale`` are the frame's metadata: its area in global screen points and
    its pixels per point. ``epoch`` must be the executor's epoch when the frame was taken;
    ``frame_seq`` is the frame's sequence number. ``capture_ns`` / ``arrival_ns`` are the
    frame's timestamps, optional (a test proposer has no frame).
    """

    px: float
    py: float
    confidence: float
    frame_seq: int
    epoch: int
    region: tuple[float, float, float, float]
    scale: tuple[float, float]
    capture_ns: int | None = None
    arrival_ns: int | None = None
    # When the screen is known to still look like this frame; defaults to arrival_ns. A caller
    # that has seen no newer frame for longer than the capture latency may vouch for a later
    # time (the stream only delivers frames when the screen changes).
    valid_ns: int | None = None

    @classmethod
    def from_frame(cls, frame, px: float, py: float, confidence: float, epoch: int,
                   valid_ns: int | None = None) -> "Proposal":
        """Build a proposal from an :class:`openskydive.streams.Frame`."""
        return cls(px, py, confidence, frame.seq, epoch, tuple(frame.region), tuple(frame.scale),
                   frame.capture_ns, frame.arrival_ns, valid_ns)

    @property
    def seen_ns(self) -> int | None:
        """The latest time the frame is known to match the screen."""
        return self.valid_ns if self.valid_ns is not None else self.arrival_ns

    def point(self) -> tuple[float, float]:
        """The global screen point (top-left origin) this proposal clicks."""
        return pixel_to_point(self.px, self.py, self.region, self.scale)


@dataclass(frozen=True)
class Rules:
    """Safety rules for one run. ``region`` is ``(x, y, w, h)`` in global screen points."""

    region: tuple[float, float, float, float]
    time_limit_s: float = 60.0
    max_rate_hz: float = 10.0
    min_confidence: float = 0.5

    def contains(self, x: float, y: float) -> bool:
        rx, ry, rw, rh = self.region
        return rx <= x < rx + rw and ry <= y < ry + rh


class Driver(Protocol):
    """The narrowest seam to the desktop driver: one blocking click at a global point."""

    def click(self, x: float, y: float) -> None: ...


class StepDriver(Driver, Protocol):
    """What :meth:`Executor.execute` needs beyond a click. Points are global screen points;
    ``scroll`` amounts are lines (positive dy = down); ``chord`` is in the driver's spelling
    (:func:`openskydive.executor.risk.normalize_chord`). Element calls take ``Action.element``."""

    def double_click(self, x: float, y: float) -> None: ...
    def type_text(self, text: str) -> None: ...
    def press_key(self, chord: str) -> None: ...
    def scroll(self, x: float, y: float, dx: float, dy: float) -> None: ...
    def drag(self, x0: float, y0: float, x1: float, y1: float) -> None: ...
    def element_click(self, element: str, count: int) -> None: ...
    def element_type(self, element: str, text: str) -> None: ...
    def element_key(self, element: str, chord: str) -> None: ...


@dataclass
class StepResult:
    """What :meth:`Executor.execute` did with one action, for the planner to read back.

    status:  ``ok`` (sent, driver returned), ``failed`` (driver error; the run is stopped),
             ``refused`` (not sent: a rule, the risk gate, or the run is not running),
             ``stopped`` (the run stopped part-way: typing is cut between chunks, a wait ends),
             ``returned`` (``done``/``ask``: not executed, ``action`` is the caller's object).
    message: short reason or driver detail.
    ms:      wall time from the checks passing to the driver returning (0 if never sent).
    """

    status: str
    message: str
    kind: str
    ms: float = 0.0
    epoch: int = 0
    action: Action | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["action"] = None if self.action is None else asdict(self.action)
        return d


@dataclass
class StopReport:
    reason: str  # time_limit | region_violation | user_input | driver_error | requested | ...
    detail: str | None
    clicks_sent: int
    last_proposal: dict | None
    dropped: dict[str, int]
    epoch: int  # epoch after the stop
    stopped_ns: int
    trigger_ns: int | None = None  # when the triggering event happened, if known (user input)
    # A click already in flight when the stop came is not interrupted (the driver call blocks);
    # it is counted in clicks_sent once it returns.
    click_in_flight_at_stop: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Pending:
    proposal: Proposal
    point: tuple[float, float]
    received_ns: int


class Executor:
    """Run rules around a serial driver. ``start()`` begins a run; ``stop()`` ends it.

    ``propose()`` never blocks: it returns ``"pending"`` or ``"dropped:<reason>"``. A worker
    thread sends pending proposals. Each sent click appends one telemetry line (stages
    ``frame_captured`` / ``frame_received`` from the frame when known, ``decision_made`` =
    proposal received by the executor, ``action_sent``, ``action_acked``).
    """

    def __init__(
        self,
        driver: Driver,
        rules: Rules,
        telemetry_path: str | Path | None = None,
        clock: Callable[[], int] = now_ns,
        on_stop: Callable[[StopReport], None] | None = None,
        place_check: Callable[[list[tuple[float, float]] | None], str | None] | None = None,
    ):
        self.driver = driver
        self.rules = rules
        self.telemetry_path = telemetry_path
        self.clock = clock
        self.on_stop = on_stop
        # Topmost-window check before a step (e.g. loop.guard.WindowGuard.check): given the
        # points the action touches (None = no point: element, type, key), returns what is wrong.
        self.place_check = place_check
        self._cond = threading.Condition()
        self._driver_lock = threading.Lock()  # the driver is serial: one call at a time
        self._epoch = 0
        self._running = False
        self._pending: _Pending | None = None
        self._deadline_ns = 0
        self._last_sent_ns: int | None = None
        self._last_acked_ns: int | None = None
        self._in_flight = False
        self._worker: threading.Thread | None = None
        self.clicks_sent = 0
        self.dropped: Counter[str] = Counter()
        self.last_proposal: Proposal | None = None
        self.report: StopReport | None = None
        self.sent: list[dict] = []  # per click: point, epoch, frame_seq, sent/acked ns

    # -- state ----------------------------------------------------------------------

    @property
    def epoch(self) -> int:
        """Tag proposals with this; it changes on every stop."""
        with self._cond:
            return self._epoch

    @property
    def running(self) -> bool:
        with self._cond:
            return self._running

    @property
    def last_sent_ns(self) -> int | None:
        with self._cond:
            return self._last_sent_ns

    @property
    def in_flight(self) -> bool:
        """A click has been sent and not yet acknowledged."""
        with self._cond:
            return self._in_flight

    @property
    def last_acked_ns(self) -> int | None:
        """When the last click was acknowledged; proposals whose frame is not known to be current
        after it (``Proposal.seen_ns``) are not used."""
        with self._cond:
            return self._last_acked_ns

    @property
    def has_pending(self) -> bool:
        """A proposal is waiting to be sent."""
        with self._cond:
            return self._pending is not None

    # -- run --------------------------------------------------------------------------

    def start(self) -> "Executor":
        w = self._worker
        if w is not None and not self.running:
            w.join()  # outside the lock: the stopping worker needs it to exit
        with self._cond:
            if self._running:
                raise RuntimeError("executor already running")
            self._running = True
            self.report = None
            self.clicks_sent = 0
            self.dropped = Counter()
            self.sent = []
            self._deadline_ns = self.clock() + int(self.rules.time_limit_s * 1e9)
            self._worker = threading.Thread(target=self._run, name="executor", daemon=True)
            self._worker.start()
        return self

    def propose(self, p: Proposal) -> str:
        received = self.clock()
        with self._cond:
            self.last_proposal = p
            if not self._running:
                return self._drop("not_running")
            if p.epoch != self._epoch:
                return self._drop("stale_epoch")
            if received >= self._deadline_ns:
                verdict = self._drop("time_limit")
                self._stop_locked("time_limit", None)
                return verdict
            if p.confidence < self.rules.min_confidence:
                return self._drop("low_confidence")
            x, y = p.point()
            if not self.rules.contains(x, y):
                verdict = self._drop("region_violation")
                self._stop_locked("region_violation", f"proposed ({x:.1f}, {y:.1f}) outside {self.rules.region}")
                return verdict
            if self._pending is not None:
                self.dropped["superseded"] += 1
            self._pending = _Pending(p, (x, y), received)
            self._cond.notify_all()
            return "pending"

    def stop(self, reason: str = "requested", detail: str | None = None, trigger_ns: int | None = None) -> StopReport:
        """Stop the run (idempotent: the first reason wins) and return the report."""
        with self._cond:
            if self._running:
                self._stop_locked(reason, detail, trigger_ns)
            report = self.report
        return report

    def pause_deadline(self) -> int:
        """Hold the time limit while the user is asked to confirm; returns the ns that were left
        (give them to :meth:`resume_deadline`)."""
        with self._cond:
            left = self._deadline_ns - self.clock()
            self._deadline_ns = 1 << 62
            return left

    def resume_deadline(self, left_ns: int) -> None:
        with self._cond:
            self._deadline_ns = self.clock() + max(0, left_ns)
            self._cond.notify_all()

    def wait(self, timeout: float | None = None) -> StopReport | None:
        """Block until the run has stopped and no click is in flight."""
        w = self._worker
        if w is not None:
            w.join(timeout)
        return self.report

    # -- step path --------------------------------------------------------------------

    TYPE_CHUNK = 8  # characters per driver call when typing, so a stop cuts a long text short

    def execute(self, action: Action, epoch: int,
                confirm: Callable[[Action, str], bool] | None = None) -> StepResult:
        """Run one resolved action now and return what happened (blocking, one at a time).

        ``epoch`` is :attr:`epoch` as read when the planner observed the screen; an action
        decided before a stop is refused. ``done`` and ``ask`` come back untouched as
        ``returned``. A risky action (the planner's flag or :func:`risk.local_risk`) is sent
        only if ``confirm(action, why)`` returns True; with no ``confirm`` it is refused.
        Rule violations that would also stop the fast path (outside the region, time limit,
        window check) stop the run.
        """
        from .risk import local_risk, normalize_chord

        k = action.kind
        if k in ("done", "ask"):
            return StepResult("returned", k, k, epoch=epoch, action=action)
        refuse = self._step_check(action, epoch)
        if refuse is not None:
            return refuse
        chord = None
        if k == "key":
            try:
                chord = normalize_chord(action.text or "")
            except ValueError as e:
                return StepResult("refused", f"bad_key: {e}", k, epoch=epoch)
        if k == "type" and (not action.text or any(c in action.text for c in "\n\r\t")):
            return StepResult("refused", "bad_text: type is one non-empty line; send Return/Tab as key", k, epoch=epoch)
        why = local_risk(action) or ("planner marked risky" if action.risky else None)
        if why is not None:
            if confirm is None:
                return StepResult("refused", f"risky_unconfirmed: {why}", k, epoch=epoch)
            if not confirm(action, why):
                return StepResult("refused", f"declined: {why}", k, epoch=epoch)
            refuse = self._step_check(action, epoch)  # the run may have stopped while the user decided
            if refuse is not None:
                return refuse
        if k == "wait":
            return self._step_wait(action, epoch)

        points = None
        if action.element is None and action.needs_place():
            points = [action.point] + ([action.to_point] if k == "drag" else [])
        elif k in ("drag", "scroll"):
            # Element.scroll was measured landing outside a web list (on another element), and
            # Computer.drag from an Element is untested: both take a point.
            return StepResult("refused", f"unsupported: {k} needs a point, not an element", k, epoch=epoch)
        if self.place_check is not None and k != "wait":
            bad = self.place_check(points)
            if bad is not None:
                self.stop("window_guard", bad)
                return StepResult("refused", f"window_guard: {bad}", k, epoch=epoch)

        d, el = self.driver, action.element
        if k in ("click", "double_click"):
            n = 1 if k == "click" else 2
            calls = [lambda: d.element_click(el, n)] if el else [lambda: (d.click if n == 1 else d.double_click)(*action.point)]
        elif k == "type":
            if el:
                calls = [lambda: d.element_type(el, action.text)]
            else:
                t = action.text
                calls = [lambda c=t[i:i + self.TYPE_CHUNK]: d.type_text(c) for i in range(0, len(t), self.TYPE_CHUNK)]
        elif k == "key":
            calls = [lambda: d.element_key(el, chord)] if el else [lambda: d.press_key(chord)]
        elif k == "scroll":
            calls = [lambda: d.scroll(*action.point, action.dx, action.dy)]
        elif k == "drag":
            calls = [lambda: d.drag(*action.point, *action.to_point)]
        else:
            return StepResult("refused", f"unknown_kind: {k}", k, epoch=epoch)

        t0 = self.clock()
        with self._driver_lock:
            for i, call in enumerate(calls):
                if i and self._step_check(action, epoch) is not None:
                    return StepResult("stopped", f"run stopped after {i}/{len(calls)} chunks", k,
                                      (self.clock() - t0) / 1e6, epoch)
                with self._cond:
                    self._in_flight = True
                try:
                    call()
                except Exception as e:  # noqa: BLE001 - any driver failure ends the run
                    self.stop("driver_error", repr(e))
                    return StepResult("failed", repr(e), k, (self.clock() - t0) / 1e6, epoch)
                finally:
                    with self._cond:
                        self._in_flight = False
                        self._last_acked_ns = self.clock()
        ms = (self.clock() - t0) / 1e6
        with self._cond:
            stopped = not self._running
        # The driver call itself is not interruptible: if a stop came while it ran, say so.
        if stopped:
            return StepResult("stopped", f"sent, but the run stopped during it: {self.report and self.report.reason}",
                              k, ms, epoch)
        return StepResult("ok", "sent", k, ms, epoch)

    def _step_check(self, action: Action, epoch: int) -> StepResult | None:
        """The run rules for a step; a refusal result, or None to go ahead."""
        k = action.kind
        with self._cond:
            if not self._running:
                return StepResult("refused", "not_running", k, epoch=epoch)
            if epoch != self._epoch:
                return StepResult("refused", "stale_epoch", k, epoch=epoch)
            if self.clock() >= self._deadline_ns:
                self._stop_locked("time_limit", None)
                return StepResult("refused", "time_limit", k, epoch=epoch)
            if not action.resolved():
                return StepResult("refused", "unresolved: no point or element", k, epoch=epoch)
            if action.element is None and action.needs_place():
                for p in [action.point] + ([action.to_point] if k == "drag" else []):
                    if not self.rules.contains(*p):
                        self._stop_locked("region_violation", f"{k} at {p} outside {self.rules.region}")
                        return StepResult("refused", f"region_violation: {p}", k, epoch=epoch)
        return None

    def _step_wait(self, action: Action, epoch: int) -> StepResult:
        t0 = self.clock()
        end = t0 + int(max(0.0, action.seconds) * 1e9)
        with self._cond:
            while self._running and self._epoch == epoch:
                now = self.clock()
                if now >= self._deadline_ns:
                    self._stop_locked("time_limit", None)
                    break
                if now >= end:
                    return StepResult("ok", "waited", "wait", (now - t0) / 1e6, epoch)
                self._cond.wait((min(end, self._deadline_ns) - now) / 1e9)
        return StepResult("stopped", "run stopped during wait", "wait", (self.clock() - t0) / 1e6, epoch)

    # -- internals --------------------------------------------------------------------

    def _drop(self, reason: str) -> str:
        self.dropped[reason] += 1
        return f"dropped:{reason}"

    def _stop_locked(self, reason: str, detail: str | None, trigger_ns: int | None = None) -> None:
        if not self._running:
            return
        self._running = False
        self._epoch += 1
        if self._pending is not None:
            self.dropped["discarded_on_stop"] += 1
            self._pending = None
        lp = self.last_proposal
        self.report = StopReport(
            reason=reason, detail=detail, clicks_sent=self.clicks_sent,
            last_proposal=asdict(lp) if lp is not None else None, dropped=dict(self.dropped),
            epoch=self._epoch, stopped_ns=self.clock(), trigger_ns=trigger_ns,
            click_in_flight_at_stop=self._in_flight,
        )
        self._cond.notify_all()
        if self.on_stop is not None:
            # Called under the lock; must not call back into the executor.
            self.on_stop(self.report)

    def _next(self) -> _Pending | None:
        """Wait for a sendable proposal; None when the run is over. Called with the lock held."""
        min_gap = int(1e9 / self.rules.max_rate_hz) if self.rules.max_rate_hz > 0 else 0
        while True:
            if not self._running:
                return None
            now = self.clock()
            if now >= self._deadline_ns:
                self._stop_locked("time_limit", None)
                return None
            wake = self._deadline_ns
            if self._pending is not None:
                ready = self._last_sent_ns + min_gap if self._last_sent_ns is not None else now
                if now >= ready:
                    pend, self._pending = self._pending, None
                    p = pend.proposal
                    if p.epoch != self._epoch:
                        self._drop("stale_epoch")
                        continue
                    if p.seen_ns is not None and self._last_acked_ns is not None and p.seen_ns < self._last_acked_ns:
                        self._drop("frame_before_last_click")
                        continue
                    if not self.rules.contains(*pend.point):  # checked on propose; kept as a last guard
                        self._stop_locked("region_violation", f"{pend.point} outside {self.rules.region}")
                        return None
                    return pend
                wake = min(wake, ready)
            self._cond.wait(max(0.0, (wake - now) / 1e9))

    def _run(self) -> None:
        while True:
            with self._cond:
                pend = self._next()
                if pend is None:
                    return
                timer = CycleTimer(cycle=self.clicks_sent, clock=self.clock)
                p = pend.proposal
                if p.capture_ns is not None:
                    timer.mark("frame_captured", p.capture_ns)
                if p.arrival_ns is not None:
                    timer.mark("frame_received", p.arrival_ns)
                timer.mark("decision_made", pend.received_ns)
                sent = timer.mark("action_sent")
                self._last_sent_ns = sent
                self._in_flight = True
            error = None
            try:
                with self._driver_lock:
                    self.driver.click(*pend.point)
            except Exception as e:  # noqa: BLE001 - any driver failure ends the run
                error = e
            acked = timer.mark("action_acked")
            with self._cond:
                self._in_flight = False
                self._last_acked_ns = acked
                if error is None:
                    self.clicks_sent += 1
                    if self.report is not None:  # stopped while this click was in flight
                        self.report.clicks_sent = self.clicks_sent
                    self.sent.append({"x": pend.point[0], "y": pend.point[1], "epoch": p.epoch,
                                      "frame_seq": p.frame_seq, "sent_ns": sent, "acked_ns": acked})
                else:
                    self._stop_locked("driver_error", repr(error))
            if self.telemetry_path is not None:
                rec = timer.record()
                rec.update(point=list(pend.point), frame_seq=p.frame_seq, epoch=p.epoch, ok=error is None)
                with open(self.telemetry_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, separators=(",", ":")) + "\n")
