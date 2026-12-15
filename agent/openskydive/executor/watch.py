"""Stop on user input: a listen-only event tap that tells the user's input from our clicks.

The driver posts our clicks with ``CGEventPost`` from its own process, so we cannot tag
them. Instead every event carries ``kCGEventSourceUnixProcessID``: the pid of the process
that posted it, 0 for hardware input. The tap helper (``native/dist/SkydiveInput.app``)
reports that pid with each event and the executable path the first time a pid appears; an
event whose poster is the driver executable is ours, anything else is input the executor
did not make.
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from openskydive.streams.screen import now_ns

from .driver import DRIVER_EXECUTABLE_SUFFIX

DEFAULT_HELPER = (
    Path(__file__).resolve().parents[2] / "native" / "dist" / "SkydiveInput.app" / "Contents" / "MacOS" / "skydive-input"
)

# CGEventType values
KEY_DOWN = 10
MOUSE_DOWN_UP = {1, 2, 3, 4, 25, 26}
MOUSE_MOTION = {5, 6, 7, 27}
SCROLL = 22
MOUSE = MOUSE_DOWN_UP | MOUSE_MOTION | {SCROLL}
ESC_KEYCODE = 53
TYPE_NAMES = {1: "left_down", 2: "left_up", 3: "right_down", 4: "right_up", 5: "mouse_moved",
              6: "left_dragged", 7: "right_dragged", 10: "key_down", 22: "scroll", 25: "other_down",
              26: "other_up", 27: "other_dragged"}


class InputMonitoringPermissionError(PermissionError):
    pass


@dataclass(frozen=True)
class InputEvent:
    type: int
    ts: int  # CGEvent timestamp (ns since boot, same clock as rx)
    rx: int  # CLOCK_UPTIME_RAW ns when the tap callback ran
    x: float
    y: float
    pid: int  # poster's pid; 0 = hardware
    state: int  # kCGEventSourceStateID
    key: int | None = None
    path: str | None = None
    read_ns: int = 0  # when Python parsed it

    @property
    def name(self) -> str:
        return TYPE_NAMES.get(self.type, str(self.type))

    @classmethod
    def from_json(cls, d: dict, read_ns: int = 0) -> "InputEvent":
        return cls(d["t"], d["ts"], d["rx"], d["x"], d["y"], d["pid"], d["state"], d.get("key"), d.get("path"), read_ns)


class Classifier:
    """Sort events into ``own`` (posted by the driver), ``user`` (a stop) or ``ignore``.

    User input that stops a run: any mouse event (move, drag, button, scroll) and the Esc
    key, from hardware or from any process other than the driver. Other keys are ignored.
    """

    def __init__(self, own_suffix: str = DRIVER_EXECUTABLE_SUFFIX):
        self.own_suffix = own_suffix
        self.own_pids: set[int] = set()
        self.paths: dict[int, str] = {}

    def __call__(self, ev: InputEvent) -> str:
        if ev.path is not None:
            self.paths[ev.pid] = ev.path
            if ev.path.endswith(self.own_suffix):
                self.own_pids.add(ev.pid)
        if ev.pid != 0 and ev.pid in self.own_pids:
            return "own"
        if ev.type == KEY_DOWN:
            return "user" if ev.key == ESC_KEYCODE else "ignore"
        if ev.type in MOUSE:
            return "user"
        return "ignore"


class InputWatch:
    """Run the tap helper; call ``on_user(event)`` for user input, ``on_own(event)`` for ours.

    Callbacks run on the reader thread. ``record=True`` keeps every event in ``events``
    as ``(class, event)`` for measurements.
    """

    def __init__(
        self,
        on_user: Callable[[InputEvent], None],
        on_own: Callable[[InputEvent], None] | None = None,
        helper: str | Path | None = None,
        record: bool = False,
        start_timeout: float = 5.0,
    ):
        self.on_user = on_user
        self.on_own = on_own
        self.helper = Path(helper or os.environ.get("OPENSKYDIVE_INPUT_HELPER", DEFAULT_HELPER))
        self.record = record
        self.start_timeout = start_timeout
        self.classify = Classifier()
        self.events: list[tuple[str, InputEvent]] = []
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "InputWatch":
        if not self.helper.exists():
            raise FileNotFoundError(f"{self.helper} not built (run native/build.sh)")
        self._proc = subprocess.Popen([str(self.helper)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE)
        fd = self._proc.stdout.fileno()
        r, _, _ = select.select([fd], [], [], self.start_timeout)
        line = self._proc.stdout.readline() if r else b""
        try:
            hello = json.loads(line) if line else {}
        except json.JSONDecodeError:
            hello = {}
        if not hello.get("ready"):
            err = self._proc.stderr.read1(4096).decode(errors="replace") if self._proc.poll() is not None else ""
            self.close()
            if hello.get("listen_access") is False:
                raise InputMonitoringPermissionError(
                    "Input Monitoring is not granted to SkydiveInput.app (System Settings > Privacy & Security > "
                    f"Input Monitoring): {self.helper.parents[2]}")
            raise RuntimeError(f"input helper did not start: {line!r} {err}")
        self._thread = threading.Thread(target=self._read, name="input-watch", daemon=True)
        self._thread.start()
        return self

    def _read(self) -> None:
        for line in self._proc.stdout:
            t = now_ns()
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "t" not in d:
                continue  # tap re-enabled notices etc.
            ev = InputEvent.from_json(d, t)
            c = self.classify(ev)
            if self.record:
                self.events.append((c, ev))
            if c == "user":
                self.on_user(ev)
            elif c == "own" and self.on_own is not None:
                self.on_own(ev)

    def close(self) -> None:
        p = self._proc
        if p is None:
            return
        self._proc = None
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(2)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if self._thread is not None:
            self._thread.join(1)

    def __enter__(self) -> "InputWatch":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()


def guard(executor, watch_kwargs: dict | None = None) -> InputWatch:
    """Wire an InputWatch to an executor: user input stops it, and so does any of our own
    button events landing outside the allowed region (the pointer escaped)."""

    def on_user(ev: InputEvent) -> None:
        detail = f"{ev.name}" + (f" key={ev.key}" if ev.key is not None else "") + f" pid={ev.pid} at ({ev.x:.0f}, {ev.y:.0f})"
        executor.stop("user_input", detail, trigger_ns=ev.rx)

    def on_own(ev: InputEvent) -> None:
        if ev.type in MOUSE_DOWN_UP and not executor.rules.contains(ev.x, ev.y):
            executor.stop("pointer_outside_region", f"own {ev.name} at ({ev.x:.0f}, {ev.y:.0f})", trigger_ns=ev.rx)

    return InputWatch(on_user, on_own, **(watch_kwargs or {}))
