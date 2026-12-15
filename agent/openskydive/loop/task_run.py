"""``openskydive run task "<sentence>"``: carry out a task on screen, step by step.

Each step: wait for the screen to settle, observe the scoped app (accessibility tree through the
executor's own driver session, plus the newest frame of its window), ask the planner for one
action, resolve a visual ``target`` to a point with the fast click engine on that frame, and run
the action through the executor. Esc or any mouse movement by the user stops at once.

Scope: one app (``--app``), or the dedicated browser window opened for ``--url``, or the frontmost
app at start. Every action must stay inside it: element identifiers must come from that app's
tree, points must fall inside its front window, and before every action the window guard checks
that the app's window is frontmost and on top where the action lands.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from .guard import WindowGuard
from .windows import on_screen_windows

TERMINALS = ("Terminal", "iTerm", "Code", "Claude", "Warp", "Ghostty", "kitty", "Alacritty")


# ---- scope ---------------------------------------------------------------------------------

def front_window(pid: int):
    """The app's frontmost normal window, from the window server's list."""
    for w in on_screen_windows():
        if w.pid == pid and w.layer == 0 and w.bounds[2] > 50 and w.bounds[3] > 50:
            return w
    return None


def frontmost_pid() -> int | None:
    w = next((w for w in on_screen_windows() if w.layer == 0 and w.bounds[2] > 50 and w.bounds[3] > 50), None)
    return w.pid if w else None


def app_name_of(pid: int) -> str:
    """The ``.app`` bundle name of a process ("Calculator"), else its executable name."""
    path = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    for part in reversed(Path(path).parts):
        if part.endswith(".app"):
            return part[:-4]
    return Path(path).name


def ancestors() -> set[int]:
    out, pid = set(), os.getpid()
    while pid > 1:
        out.add(pid)
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        pid = int(r) if r.isdigit() else 1
    return out


@dataclass
class Scope:
    """The one app a run may touch."""

    pid: int
    name: str
    app_ref: Any  # what the driver's computer.app() takes for it (name or app reference)
    region: tuple[float, float, float, float]
    selector: str = ""  # the driver's app selector, from the first tree read
    ignore_pids: tuple[int, ...] = ()  # the host's own overlay windows (see WindowGuard)
    window: int | None = None  # the chosen window's number when the app has several (app_windows)

    def guard(self) -> WindowGuard:
        return WindowGuard(self.pid, self.region, ignore_pids=self.ignore_pids, window=self.window)

    def fallback_selector(self) -> str:
        """What stands in for the driver's selector when a tree header carries none (the driver
        leaves it out when it does not report exactly one ordinary window, e.g. for an app that
        has just been started again): the name the driver resolved to this one app, which
        ``computer.app()`` takes just as well. Empty if the app is known by a number only."""
        return self.app_ref if isinstance(self.app_ref, str) else ""

    def refresh(self) -> bool:
        """Follow the chosen window (else the app's front window); True if its bounds changed."""
        w = None
        if self.window is not None:
            w = next((x for x in on_screen_windows() if x.number == self.window), None)
        if w is None:
            w = front_window(self.pid)
        if w is None or tuple(w.bounds) == tuple(self.region):
            return False
        self.region = tuple(w.bounds)
        return True


def driver_app_ref(computer, name: str):
    """``name`` if the driver resolves it to one app, else the app reference of the foreground
    instance among several with that name (e.g. a second Chrome with its own profile)."""
    try:
        computer.app(name).read(view="tree")
        return name
    except Exception as e:  # noqa: BLE001 - the SDK raises its own error type
        if "no unique match" not in str(e):
            raise
    wins = computer.list_windows(app_name=name)["windows"]
    fg = [w for w in wins if w["app_is_foreground"]]
    if not fg:
        raise RuntimeError(f"several apps are named {name!r} and none is in front")
    return fg[0]["app_id"]


def wait_front(pid: int, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if frontmost_pid() == pid and front_window(pid) is not None:
            return True
        time.sleep(0.1)
    return False


# ---- settle --------------------------------------------------------------------------------

def settle(stream, quiet_s: float = 0.25, cap_s: float = 2.0) -> float:
    """Wait until the window's pixels have not changed for ``quiet_s`` (at most ``cap_s``).
    Returns the time waited in ms. Frames identical to the previous one do not count."""
    from openskydive.streams import ChangeGate

    t0 = time.monotonic()
    gate = ChangeGate(step=4)
    f = stream.latest()
    if f is None:
        return 0.0
    gate.update(f.pixels)
    seq, last_change = f.seq, time.monotonic()
    while time.monotonic() - t0 < cap_s:
        left = quiet_s - (time.monotonic() - last_change)
        if left <= 0:
            break
        nf = stream.wait_newer(seq, timeout=left)
        if nf is None:
            continue
        seq = nf.seq
        if gate.update(nf.pixels).changed:
            last_change = time.monotonic()
    return (time.monotonic() - t0) * 1000


# ---- terminal prompts ------------------------------------------------------------------------

def make_confirm(read_line: Callable[[], str | None], log=print):
    def confirm(action, why: str) -> bool:
        log(f"\n  CONFIRM ({why}): {action.kind} {action.element or action.target or ''} "
            f"{action.text or ''} - {action.reason}\n  Proceed? [y/N] ", end="")
        ans = read_line()
        ok = (ans or "").strip().lower() in ("y", "yes")
        log("yes" if ok else "no")
        return ok
    return confirm


def stdin_line() -> str | None:
    line = sys.stdin.readline()
    return line.rstrip("\n") if line else None


# ---- the run -------------------------------------------------------------------------------

@dataclass
class TaskRun:
    """Everything the step loop needs, injectable for tests."""

    computer: Any
    executor: Any
    stream: Any
    scope: Scope
    resolve: Callable | None
    plan: Callable
    confirm: Callable
    restart_stream: Callable[[tuple], Any] | None = None
    app_for: Callable[[str], Any] | None = None  # selector -> the executor driver's App object
    settle_quiet_s: float = 0.25
    log: Callable = print
    obs: Any = None
    epoch: int = 0
    stages: list[dict] = field(default_factory=list)
    read_obs: Any = None
    # Send an element click as a point click at the element's centre when that is safe
    # (openskydive.loop.point_click); False: always through the driver's element action.
    point_clicks: bool = True
    before_read: Any = None  # the frame just before the tree read: what the bounds are known to match

    def observe(self):
        from openskydive.planner.observe import make_observation

        t0 = time.perf_counter()
        settle_ms = settle(self.stream, self.settle_quiet_s) if self.stream is not None else 0.0
        if self.scope.refresh():
            self.executor.rules = type(self.executor.rules)(**{**self.executor.rules.__dict__, "region": self.scope.region})
            if self.restart_stream is not None:
                self.stream = self.restart_stream(self.scope.region)
        guard = self.scope.guard()
        self.executor.place_check = guard.check
        t1 = time.perf_counter()
        if self.app_for is not None and not self.scope.selector:
            # Learn the selector once, then always read through the App object the executor's
            # element actions use (element numbers are bound to the App object that read them).
            from openskydive.planner.observe import make_observation as _mk
            first = self.computer.app(self.scope.app_ref)
            self.scope.selector = _mk(first.read(view="tree").text).selector
            bind = getattr(getattr(self.app_for, "__self__", None), "bind", None)
            if not self.scope.selector and bind is not None:
                # The header names no selector (several windows, or an app just started again).
                # Element ids then use one of ours, bound to the App object every read and
                # element action goes through.
                self.scope.selector = f"app:{self.scope.app_ref}"
                bind(self.scope.selector, first)
            if not self.scope.selector:
                self.scope.selector = self.scope.fallback_selector()
        app = self.app_for(self.scope.selector) if self.app_for is not None and self.scope.selector \
            else self.computer.app(self.scope.app_ref)
        self.before_read = self.stream.latest() if self.stream is not None else None
        self.read_obs = app.read(view="tree")  # element details (bounds) come from this very read
        raw = self.read_obs.text
        tree_ms = (time.perf_counter() - t1) * 1000
        frame = self.stream.latest() if self.stream is not None else None
        obs = make_observation(raw, frame, app=self.scope.name)
        if not obs.selector and self.scope.selector:
            obs.selector = self.scope.selector  # several windows: the header names none
        if not self.scope.selector:
            self.scope.selector = obs.selector or self.scope.fallback_selector()
        # The numbers in this tree are bound to the handle it was read through, which is the
        # scope's: the planner's identifiers must carry that selector whatever the header says.
        obs.selector = self.scope.selector
        self.obs, self.epoch = obs, self.executor.epoch
        self.stages.append({"settle_ms": round(settle_ms, 1), "tree_ms": round(tree_ms, 1),
                            "observe_ms": round((time.perf_counter() - t0) * 1000, 1)})
        return obs

    def execute(self, action):
        el = action.element
        if el is not None:
            sel = el.rpartition("#")[0]
            if not self.scope.selector or sel != self.scope.selector:
                return {"ok": False, "detail": f"refused: out_of_scope element {el!r} (scope {self.scope.selector!r})"}
        click = self.click_path(action)
        if click is not None and click["path"] == "point":
            action = replace(action, element=None, point=tuple(click["point"]))
        r = self.executor.execute(action, self.epoch, confirm=self.confirm)
        self.log(f"  -> {r.status}: {r.message} ({r.ms:.0f} ms)" if r.ms else f"  -> {r.status}: {r.message}")
        out = {"ok": r.ok, "detail": f"{r.status}: {r.message}"}
        if click is not None:
            out["click"] = click  # for the step transcript: which path, and why not the point
            self.log(f"     element click sent as {click['path']} click: {click['why']}")
        return out

    def click_path(self, action) -> dict | None:
        """For a click on an element: ``{"path": "point", "point": [x, y], "why"}`` when its centre
        can be clicked safely right now, else ``{"path": "element", "why"}``. None for anything else
        (typing keeps focusing through the element)."""
        if not self.point_clicks or action.element is None or action.kind not in ("click", "double_click"):
            return None
        from .point_click import choose
        now = self.stream.latest() if self.stream is not None else None
        pt, why = choose(action.element, read_obs=self.read_obs, region=tuple(self.scope.region),
                         before=self.before_read, now=now, covered=self.executor.place_check)
        return {"path": "point", "point": [pt[0], pt[1]], "why": why} if pt else {"path": "element", "why": why}

    def should_stop(self) -> bool:
        return not self.executor.running


def run_task_cli(args) -> int:
    """``openskydive run task``: :class:`openskydive.agent.Agent` with terminal prompts for risky steps
    and questions."""
    from openskydive.agent import Agent
    from openskydive.planner.model import have_credentials, needed_variable

    log = print
    if not have_credentials():
        log(f"{needed_variable()} is not set in this shell: the planner needs it (export it, then run again).")
        return 2

    def authorize(title: str, code: str) -> bool:
        if "[risky:" not in title:
            return True
        print(f"\n  CONFIRM: {title}\n  ({code})\n  Proceed? [y/N] ", end="", flush=True)
        ans = (stdin_line() or "").strip().lower()
        log("yes" if ans in ("y", "yes") else "no")
        return ans in ("y", "yes")

    def answer(question: str) -> str | None:
        print(f"\nQUESTION: {question}\n  answer (empty line ends): ", end="", flush=True)
        return stdin_line()

    agent = Agent(app=args.app, url=args.url, dry_page=args.dry_page, mode=getattr(args, "mode", "plan"),
                  model=args.model, effort=args.effort or None, engine=args.engine, engine_side=args.engine_side,
                  min_confidence=args.min_confidence, max_steps=args.max_steps,
                  max_plans=getattr(args, "max_plans", 8), time_limit_s=args.time_limit, out=args.out, log=log,
                  point_clicks=not getattr(args, "element_clicks", False))
    try:
        text = agent.run(args.task, authorize=authorize, answer=answer)
    except RuntimeError as e:
        log(f"cannot start: {e}")
        return 3
    log(f"\nANSWER: {text}")
    return 0 if agent.result is not None and agent.result.status == "done" else 1
