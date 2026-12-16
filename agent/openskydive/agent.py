"""The openSkydive agent as a library call: a task sentence in, the final answer text out.

The planner sets direction (a short plan per call); the stream-driven runner carries the steps out
through the CUA driver without a planner call between them, checks each step on the screen stream,
and goes back to the planner only on an event (a check failed, the screen changed unexpectedly, a
risky step is next, the plan is used up). ``mode="step"`` (one planner call per action) remains for
comparison and as a fallback.

Nothing here assumes a terminal::

    agent = Agent(app="Calculator")
    answer = agent.run("compute 12 times 7", on_event=..., authorize=...)
    agent.stop()  # from any thread: stops at once, like the user's mouse or Esc

``on_event(kind, data)`` is called with ``"tool_call"`` before each action
(``{"name": "computer", "arguments": {"code", "title"}, "action": {...}, "risky": why or None}``),
then ``"tool_result"`` (``{"name", "result", "ms"}``) or ``"tool_error"`` (``{"name", "error"}``).
``code`` is the action written as computer-use SDK calls (``computer.click(at=(x, y))``,
``app.element(22).click()``, ``computer.type_text('Ada')``, ``computer.press_key('return')``,
``computer.scroll(...)``, ``computer.drag(...)``, ``time.sleep(s)``); ``title`` is a short human line
that ends with ``[risky: <why>]`` when the planner or a local rule marks the step risky.

``authorize(title, code) -> bool`` is called before every action and is the only place a risky step
is confirmed; False means the action is not run (the planner hears "declined"). Without it,
ordinary steps run and risky steps are refused. ``answer(question) -> str | None`` lets the agent
ask the user mid-task; without it, a question ends the run and is returned as the answer.
Callbacks run on the calling thread; an async host wraps them (``run_coroutine_threadsafe``).

While ``authorize`` is open the user is answering it, so their mouse does not stop the run (Esc and
``stop()`` still do), nor for :data:`CONFIRM_GRACE_S` after the answer; the run's time limit is held.
An answer that does not come within ``confirm_timeout_s`` ends the run (stop reason
``confirm_timeout``) and the step is not run.

``agent.preview(task, on_event=...)`` observes and plans once and reports every planned step as a
``tool_call`` with ``preview: True`` and ``point`` (a located target, or an element's centre from
the tree bounds) and runs nothing. ``Agent(on_user_input=cb)`` hands the user's input to the host:
``cb(event)`` returns "stop", "continue", or anything else to pause before the next action until
``agent.resume()``. One Agent loads the click engine once and keeps it for every later ``run``
(``agent.load_engine()`` starts it early; ``Agent(locator=...)`` shares one between agents).
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from openskydive.actions import Action
from openskydive.loop.engines import default_engine
from openskydive.executor.risk import local_risk

OnEvent = Callable[[str, dict], None]
Authorize = Callable[[str, str], bool]

# After a confirmation is answered the user's hand is still on the way back from the prompt: their
# mouse does not count as taking over for this long.
CONFIRM_GRACE_S = 1.0


def action_code(a: Action, element_number: str | None = None) -> str:
    """The action as computer-use SDK calls (what a host's input/risk rules read)."""
    el = f"app.element({element_number})" if element_number else None
    pt = f"at=({a.point[0]:.0f}, {a.point[1]:.0f})" if a.point else ""
    k = a.kind
    if k in ("click", "double_click"):
        opt = "ClickOption(count=2)" if k == "double_click" else ""
        return f"{el}.click({opt})" if el else f"computer.click({opt + ', ' if opt else ''}{pt})"
    if k == "type":
        return (f"{el}.focus(); " if el else "") + f"computer.type_text({a.text!r})"
    if k == "key":
        return f"{el}.press_key({a.text!r})" if el else f"computer.press_key({a.text!r})"
    if k == "scroll":
        moves = []
        if a.dy:
            moves.append(f"computer.scroll({'down' if a.dy > 0 else 'up'!r}, {pt}, pages={abs(a.dy) / 10:g})")
        if a.dx:
            moves.append(f"computer.scroll({'right' if a.dx > 0 else 'left'!r}, {pt}, pages={abs(a.dx) / 10:g})")
        return "; ".join(moves)
    if k == "drag":
        return (f"computer.drag(({a.point[0]:.0f}, {a.point[1]:.0f}), ({a.to_point[0]:.0f}, {a.to_point[1]:.0f}))"
                if a.point and a.to_point else "computer.drag(...)")
    if k == "wait":
        return f"time.sleep({a.seconds:g})"
    return f"# {k}"


def action_title(a: Action, label: str = "", why: str | None = None) -> str:
    """A short human line: what, where, why; ``[risky: ...]`` when it is."""
    where = label or a.target or ""
    what = {"click": "Click", "double_click": "Double-click", "type": "Type", "key": "Press",
            "scroll": "Scroll", "drag": "Drag", "wait": "Wait"}.get(a.kind, a.kind)
    parts = [what]
    if a.kind == "type":
        parts.append(repr(a.text) + (f" into {where}" if where else ""))
    elif a.kind == "key":
        parts.append(a.text or "")
    elif a.kind == "wait":
        parts.append(f"{a.seconds:g} s")
    elif where:
        parts.append(where + (f" to {a.to_target}" if a.kind == "drag" and a.to_target else ""))
    title = " ".join(p for p in parts if p)
    if a.reason:
        title += f" - {a.reason}"
    if why:
        title += f" [risky: {why}]"
    return title


def _label(obs, element: str | None) -> str:
    """The element's line in the observed tree, without its number ("button Submit")."""
    if not element or obs is None:
        return ""
    from openskydive.planner.planner import _element_line, short_element
    line = _element_line(obs, element)
    n = short_element(element)
    return line.split(f"{n} ", 1)[-1].strip() if line else f"element {n}"


@dataclass
class Agent:
    """One task at a time in one scoped app. See the module docstring."""

    app: str | None = None  # the one app it may act in; None: the frontmost app at start
    url: str | None = None  # or: a page in a dedicated browser window
    dry_page: bool = False  # or: the planner's local test page
    mode: str = "plan"  # "plan" (default) or "step"
    model: str = "claude-sonnet-5-5"
    effort: str | None = "low"
    engine: str = field(default_factory=default_engine)  # MLX on Apple silicon, else PyTorch
    engine_side: int = 448
    min_confidence: float | None = None  # None: the runner's measured default
    max_steps: int = 15
    max_plans: int = 8
    time_limit_s: float = 180.0
    ignore_window_pids: tuple[int, ...] = ()  # a host overlay's process: its windows do not count as covering the app
    confirm_timeout_s: float = 120.0
    # Element clicks go out as point clicks at the element's centre when that is safe (about 100 ms
    # instead of 200-520 ms; see openskydive.loop.point_click). False: always the element action.
    point_clicks: bool = True
    # Who owns the user's input. None (default, the CLI): the user's mouse or Esc stops the run.
    # A callback: it gets each user input event as a dict and the run goes on as told: its return
    # "stop" stops, "continue" ignores the event, anything else (None, "pause") pauses before the
    # next action until resume() (the action in flight, if any, completes; the time limit is held).
    on_user_input: Callable[[dict], str | None] | None = None
    # A loaded click engine (``locate(pixels, description)``) to share between agents; None: this
    # agent loads its own once, on first use, and keeps it for every later run.
    locator: Any = None
    # Stream steps: overrides for openskydive.loop.stream_step.Presence (min_yes, min_verify, verify_side, ...).
    presence: dict = field(default_factory=dict)
    out: str | Path = "task-runs"
    log: Callable = print
    # After a run: what happened.
    result: Any = None
    transcript: Path | None = None
    page_state: dict | None = None
    stop_report: Any = None
    planner_calls: int = 0
    window_choice: dict | None = None  # which window of the app the run took, and how
    stream_steps: int = 0
    _executor: Any = field(default=None, repr=False)
    _stopped: threading.Event = field(default_factory=threading.Event, repr=False)
    _running: threading.Event = field(default_factory=threading.Event, repr=False)  # set: not paused
    _loader: Any = field(default=None, repr=False)
    _engine_box: dict = field(default_factory=dict, repr=False)
    preview_steps: list = field(default_factory=list)

    def __post_init__(self):
        self._running.set()

    # ---- engine: loaded once, kept across runs ----------------------------------------
    def load_engine(self, wait: bool = False) -> "Agent":
        """Start loading the click engine in the background (once); ``wait=True`` blocks until done."""
        if self.locator is not None:
            self._engine_box["engine"] = self.locator
        elif self._loader is None or "error" in self._engine_box:
            self._engine_box.clear()
            box = self._engine_box

            def load():
                t0 = time.perf_counter()
                try:
                    from .loop.engines import load_engine
                    box["engine"] = load_engine(self.engine, {"side": self.engine_side})
                except BaseException as e:  # noqa: BLE001
                    box["error"] = e
                box["load_s"] = round(time.perf_counter() - t0, 2)
            self._loader = threading.Thread(target=load, name="engine-load", daemon=True)
            self._loader.start()
        if wait and self._loader is not None:
            self._loader.join()
        return self

    def loaded_engine(self):
        """The click engine itself (waits for the load)."""
        if "engine" not in self._engine_box:
            self.load_engine(wait=True)
        if "error" in self._engine_box:
            raise RuntimeError(f"engine failed to load: {self._engine_box['error']!r}")
        return self._engine_box["engine"]

    def locate(self, pixels, description):
        return self.loaded_engine().locate(pixels, description)

    # ---- pause / resume (when the host owns user input) ---------------------------------
    def pause(self) -> None:
        """Hold before the next action until :meth:`resume` (or :meth:`stop`)."""
        self._running.clear()

    def resume(self) -> None:
        self._running.set()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def _wait_resumed(self, ex) -> bool:
        """Block while paused (the time limit held); False if the run stopped meanwhile."""
        if self._running.is_set():
            return ex.running
        left = ex.pause_deadline()
        try:
            while not self._running.wait(0.05):
                if not ex.running:
                    return False
        finally:
            ex.resume_deadline(left)
        return ex.running

    def window_choice_calls(self) -> int:
        return (self.window_choice or {}).get("planner_calls", 0)

    def _choose_window(self, task, name, app_name_of, make_model, answer, log):
        """When the app has several windows: pick the task's window and bring it to the front.
        Returns (window or None, None) to go on, or (None, question) to end the run with it.
        Titles and raising go through a CUA driver session (it holds the Accessibility grant; the
        process running the agent need not), opened only when there is a choice to make."""
        from .loop import app_windows as aw
        if len(aw.list_app_windows(name, app_name_of, titles=lambda pids: {})) < 2:
            return None, None
        from openskydive.executor.driver import CuaDriver
        driver = CuaDriver()
        try:
            return self._choose_among(task, name, app_name_of, make_model, answer, log, aw, driver.computer)
        finally:
            driver.close()

    def _choose_among(self, task, name, app_name_of, make_model, answer, log, aw, computer):
        wins = aw.list_app_windows(name, app_name_of, computer=computer)
        if len(wins) < 2:
            return None, None
        chooser = aw.WindowChooser(make_model(self.model, effort=self.effort))
        log(f"{name} has {len(wins)} windows; choosing the task's window from their titles "
            f"(only the titles go to the planner when the task's words do not name one)")
        ch, calls, said = aw.choose_window(task, name, wins, chooser), 0, task
        calls += ch.calls
        for _ in range(2):
            if ch.window is not None or answer is None:
                break
            reply = answer(ch.question)
            if not reply:
                break
            said = f"{task} (The user said which window: {reply})"
            ch = aw.choose_window(said, name, wins, chooser)
            calls += ch.calls
        self.window_choice = {"windows": [{"title": x.label(), "front": x.front, "pid": x.pid} for x in wins],
                              "chosen": ch.window.label() if ch.window else None, "how": ch.how,
                              "planner_calls": calls, "ms": round(ch.latency_ms, 1)}
        if ch.window is None:
            return None, ch.question
        log(f"window: {ch.window.label()!r} ({ch.how})")
        err = aw.raise_window(ch.window, name, computer=computer)
        if err:
            raise RuntimeError(f"cannot bring the window {ch.window.label()!r} to the front: {err}; "
                               f"stopped before acting, so nothing ran against another window")
        return ch.window, None

    def preview(self, task: str, *, on_event: OnEvent | None = None) -> str:
        """Observe and plan once, then report every planned step as ``tool_call`` (with ``point``:
        the located screen point of a target, or the centre of an element from the tree bounds;
        ``preview: True``) and run nothing. The steps are also left in :attr:`preview_steps`."""
        return self.run(task, on_event=on_event, _preview=True)

    def _preview(self, task, tr, emit, resolve, min_confidence) -> str:
        from openskydive.planner import make_model
        from openskydive.planner.plan import PlanPlanner

        obs = tr.observe()
        d = PlanPlanner(make_model(self.model, effort=self.effort))(
            task, obs, [], "first look at the task (a preview: the plan is shown to the user, nothing is run)")
        self.planner_calls = self.window_choice_calls() + d.calls
        self.preview_steps, end = preview_steps(d.steps, obs, tr.read_obs, resolve, min_confidence)
        for data in self.preview_steps:
            emit("tool_call", data)
        if self.transcript is not None:
            with open(self.transcript, "a", encoding="utf-8") as f:
                f.write(json.dumps({"event": "preview", "task": task, "planner_ms": round(d.latency_ms, 1),
                                    "steps": self.preview_steps, "end": end}, default=str) + "\n")
        n = len(self.preview_steps)
        return end or f"{n} step{'s' if n != 1 else ''} planned; the plan continues after them."

    def _stream_step(self, spec, tr, ex, scope, emit, authorize, own_downs):
        """One stream step on the live screen: announced and authorized once as a whole, then the
        fast model clicks on its own (every click still passes the window guard and the executor's
        region rule). Its per-decision telemetry goes next to the transcript."""
        from .loop.core import write_jsonl
        from .loop.stream_step import Presence, StreamResult, run_stream_step, window_buttons

        if not tr.wait_resumed():
            return StreamResult("stopped", "stopped", 0.0, detail="stopped while paused")
        also = "".join(f".also({d!r})" for d in spec.also)
        end = (f".until({spec.until!r})" if spec.until else "") + (f".count({spec.count})" if spec.count else "")
        code = f"stream.{'when' if spec.mode == 'when' else 'while_'}({spec.target!r}){also}{end}.click(timeout={spec.seconds:g})"
        title = "Watch the screen: " + spec.describe()
        emit("tool_call", {"name": "computer", "arguments": {"code": code, "title": title}, "risky": None,
                           "action": {"kind": "click", "target": spec.target, "stream": spec.mode}})
        if authorize is not None:
            allowed, no = tr.ask(title, code)
            if not allowed:
                emit("tool_error", {"name": "computer", "error": "declined by the user" if no == "declined" else no})
                return StreamResult("blocked", "declined", 0.0, detail=no)
        t0 = time.perf_counter()
        r = run_stream_step(spec, stream=tr.stream, executor=ex, presence=Presence(self.loaded_engine(), **self.presence),
                            stopped=lambda: tr.should_stop() or self.paused, place_check=scope.guard().check,
                            refuse=window_buttons(lambda: scope.region), mousedowns=own_downs)
        self.stream_steps += 1
        if self.transcript is not None:
            write_jsonl(self.transcript.with_suffix(f".stream{self.stream_steps}.jsonl"), r.telemetry)
        kind = "tool_result" if r.ok else "tool_error"
        emit(kind, {"name": "computer", "result" if r.ok else "error": r.summary(),
                    **({"ms": round((time.perf_counter() - t0) * 1000, 1)} if r.ok else {})})
        return r

    def stop(self, reason: str = "external", detail: str | None = None) -> None:
        """Stop now, from any thread (the run then returns)."""
        self._stopped.set()
        self._running.set()  # wake a paused run so it can end
        ex = self._executor
        if ex is not None and ex.running:
            ex.stop(reason, detail)

    def run(self, task: str, *, on_event: OnEvent | None = None, authorize: Authorize | None = None,
            answer: Callable[[str], str | None] | None = None, _preview: bool = False) -> str:
        from openskydive.executor import Executor, Rules
        from openskydive.executor.driver import CuaDriver
        from openskydive.executor.watch import InputWatch
        from openskydive.planner import Planner, make_model, run_task
        from openskydive.planner.model import endpoint_label, have_credentials, needed_variable
        from openskydive.planner.plan import PlanPlanner
        from openskydive.planner.planner import describe
        from openskydive.streams import ScreenStream

        from .loop.plan_run import MIN_CONFIDENCE, PlanRunner
        from .loop.task_run import (TERMINALS, Scope, ancestors, app_name_of, driver_app_ref,
                                    front_window, frontmost_pid, wait_front)
        from .loop.windows import on_screen_windows

        log, emit = self.log, (on_event or (lambda kind, data: None))
        if not have_credentials():
            raise RuntimeError(f"{needed_variable()} is not set: the planner needs it")
        if self._stopped.is_set():
            self._stopped.clear()  # the stop is used up here; the Agent stays reusable
            return "Stopped before starting."
        self._running.set()
        t_start = time.perf_counter()
        # ---- scope ---------------------------------------------------------------------
        page = chrome = None
        if self.url or self.dry_page:
            from .loop.click_run import open_chrome
            if self.dry_page:
                from openskydive.planner.dry_page import DryPage
                page = DryPage().start()
            url = page.url if page else self.url
            chrome = open_chrome(url, 640, Path(tempfile.gettempdir()) / "openskydive-task-chrome", pos=(80, 60))
            pid, name = chrome.pid, "Google Chrome"
            if not wait_front(pid):
                raise RuntimeError("the browser window did not come to the front")
            time.sleep(1.5)
        elif self.app:
            subprocess.run(["open", "-a", self.app], check=True)
            deadline, pid = time.monotonic() + 10, None
            while time.monotonic() < deadline and pid is None:
                p = frontmost_pid()
                if p is not None and front_window(p) is not None and self.app.lower() in app_name_of(p).lower():
                    pid = p
                time.sleep(0.1)
            if pid is None:
                raise RuntimeError(f"{self.app} did not come to the front with a window")
            name = self.app
        else:
            pid = frontmost_pid()
            if pid is None:
                raise RuntimeError("no frontmost window")
            name = app_name_of(pid)
            if pid in ancestors() or name in TERMINALS:
                raise RuntimeError(f"the frontmost app is {name}, which started this run: name the app")
        w = front_window(pid)
        self.planner_calls, self.window_choice = 0, None
        chosen = None
        if not (self.url or self.dry_page):  # a window opened for the run is the only one it may use
            chosen, ask = self._choose_window(task, name, app_name_of, make_model, answer, log)
            if ask is not None:
                return ask
            if chosen is not None:
                pid, w = chosen.pid, chosen
        log(f"scope: {name} (pid {pid}), window {tuple(round(v) for v in w.bounds)}; acting only there. Task: {task!r}")
        log(f"planner: each call sends the task, the accessibility-tree text of {name} and a downscaled "
            f"screenshot of its window to {endpoint_label(self.model)}.")

        # ---- engine loads in the background (once per Agent); only target steps wait for it
        self.load_engine()
        resolve = self.locate

        driver = CuaDriver()
        stream = watch = None
        out = Path(self.out)
        out.mkdir(parents=True, exist_ok=True)
        self.transcript = out / f"{time.strftime('%Y%m%dT%H%M%S')}_task.jsonl"
        try:
            scope = Scope(pid, name, driver_app_ref(driver.computer, name), tuple(w.bounds),
                          ignore_pids=tuple(self.ignore_window_pids),
                          window=chosen.number if chosen is not None else None)
            if self.window_choice is not None:
                with open(self.transcript, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"event": "window", **self.window_choice}) + "\n")
            stream = ScreenStream(region=scope.region).start()
            stream.wait_newer(0, timeout=3)

            def restart(region):
                nonlocal stream
                stream.close()
                stream = ScreenStream(region=region).start()
                stream.wait_newer(0, timeout=3)
                return stream

            ex = self._executor = Executor(driver, Rules(region=scope.region, time_limit_s=self.time_limit_s,
                                                         min_confidence=0.0)).start()
            if self._stopped.is_set():
                ex.stop("external", "stopped during start-up")

            gate = UserInput(ex, log, owner=self.on_user_input, pause=self.pause)
            own_downs: list[int] = []  # our own left-button-down events, for stream-step telemetry
            watch = InputWatch(gate, lambda ev: own_downs.append(ev.rx) if ev.type == 1 else None).start()

            tr = HookedTaskRun(driver.computer, ex, stream, scope, resolve,
                               Planner(make_model(self.model, effort=self.effort)),
                               lambda a, why: True, restart_stream=restart, app_for=driver.app_for, log=log,
                               emit=emit, authorize=authorize, confirming=gate.confirming,
                               confirm_timeout_s=self.confirm_timeout_s,
                               wait_resumed=lambda: self._wait_resumed(ex), point_clicks=self.point_clicks)
            log(f"ready to observe after {time.perf_counter() - t_start:.2f} s (engine "
                f"{'loaded' if 'engine' in self._engine_box else 'still loading'})")
            if _preview:
                return self._preview(task, tr, emit, resolve, MIN_CONFIDENCE if self.min_confidence is None
                                     else self.min_confidence)
            runner = None
            if self.mode == "plan":
                def read_tree() -> str:
                    app = tr.app_for(scope.selector) if scope.selector else driver.computer.app(scope.app_ref)
                    return app.read(view="tree").text

                def app_windows() -> int:
                    return sum(1 for x in on_screen_windows()
                               if x.pid == pid and x.layer == 0 and x.bounds[2] > 50 and x.bounds[3] > 50)

                def observe():
                    obs = tr.observe()
                    runner.stream = tr.stream  # observe restarts the stream when the window moved
                    return obs

                def run_stream(spec, action):
                    return self._stream_step(spec, tr, ex, scope, emit, authorize, own_downs)

                runner = PlanRunner(observe=observe, plan=PlanPlanner(make_model(self.model, effort=self.effort)),
                                    execute=tr.execute, stream=tr.stream, stopped=tr.should_stop, resolve=resolve,
                                    read_tree=read_tree, app_windows=app_windows, run_stream=run_stream,
                                    min_confidence=MIN_CONFIDENCE if self.min_confidence is None else self.min_confidence,
                                    log=log)
            cur, answers = task, 0
            while True:
                if runner is not None:
                    r = runner.run(cur, max_steps=self.max_steps, max_plans=self.max_plans, transcript=self.transcript)
                    self.planner_calls = self.window_choice_calls() + runner.planner_calls
                else:
                    r = run_task(cur, observe=tr.observe, plan=tr.plan, execute=tr.execute, resolve=resolve,
                                 should_stop=tr.should_stop, max_steps=self.max_steps,
                                 min_confidence=self.min_confidence or 0.0, transcript=self.transcript)
                    self.planner_calls += len(r.latencies_ms)
                for i, s in enumerate(r.steps, 1):
                    log(f"step {i}: {describe(s.action)} -> {s.result}")
                if r.status == "ask" and answer is not None and answers < 3 and ex.running:
                    reply = answer(r.text)
                    if reply:
                        answers += 1
                        cur = f"{task}\n(You asked: {r.text} The user answered: {reply})"
                        continue
                break
            self.result = r
            rep = self.stop_report = ex.stop("task_finished")
            with open(self.transcript, "a", encoding="utf-8") as f:
                f.write(json.dumps({"event": "stages", "mode": self.mode, "planner_calls": self.planner_calls,
                                    "observe_detail": tr.stages, "stop": rep.to_dict() if rep else None,
                                    "scope": {"name": name, "pid": pid}}, default=str) + "\n")
            log(f"RESULT: {r.status}: {r.text} (planner calls {self.planner_calls}); transcript {self.transcript}")
            if r.status in ("done", "ask"):
                return r.text
            why = rep.reason if rep is not None and rep.reason != "task_finished" else r.status
            return f"Stopped ({why}): {r.text}"
        finally:
            self._executor = None
            self._stopped.clear()  # a stop ends this run only; the Agent stays reusable
            for c in (watch, stream):
                if c is not None:
                    c.close()
            driver.close()
            if chrome is not None:
                chrome.terminate()
            if page is not None:
                self.page_state = dict(page.state)
                log(f"dry page state: {page.state}")
                if self.transcript is not None:
                    with open(self.transcript, "a", encoding="utf-8") as f:
                        f.write(json.dumps({"event": "page_state", "state": self.page_state}) + "\n")
                page.close()


class UserInput:
    """The user's input (from :class:`~openskydive.executor.watch.InputWatch`) stops the run, except
    their mouse while a confirmation is open and for :data:`CONFIRM_GRACE_S` after it: that is the
    user answering, not taking over. Esc always stops (other keys never reach here)."""

    def __init__(self, executor, log: Callable = print, clock: Callable[[], float] = time.monotonic,
                 owner: Callable[[dict], str | None] | None = None, pause: Callable[[], None] | None = None):
        self.executor, self.log, self.clock = executor, log, clock
        self.owner, self.pause = owner, pause
        self.quiet_until = 0.0
        self.ignored = 0

    def confirming(self, is_open: bool) -> None:
        self.quiet_until = float("inf") if is_open else self.clock() + CONFIRM_GRACE_S

    def __call__(self, ev) -> None:
        from openskydive.executor.watch import MOUSE
        if ev.type in MOUSE and self.clock() < self.quiet_until:
            self.ignored += 1
            return
        if self.owner is not None:
            what = self.owner({"kind": ev.name, "x": ev.x, "y": ev.y, "key": ev.key})
            if what == "continue":
                return
            if what != "stop":
                if self.pause is not None:
                    self.pause()
                return
        if self.executor.running:
            self.executor.stop("user_input", f"{ev.name} at ({ev.x:.0f}, {ev.y:.0f})", trigger_ns=ev.rx)
            self.log(f"\nSTOPPED by user input: {ev.name} at ({ev.x:.0f}, {ev.y:.0f})")


def call_data(action: Action, obs) -> dict:
    """The ``tool_call`` payload for an action."""
    from openskydive.planner.planner import short_element
    why = local_risk(action) or ("planner marked risky" if action.risky else None)
    return {"name": "computer",
            "arguments": {"code": action_code(action, short_element(action.element)),
                          "title": action_title(action, _label(obs, action.element), why)},
            "action": {k: v for k, v in action.__dict__.items() if v not in (None, 0.0, "", False)},
            "risky": why}


def preview_steps(steps, obs, read_obs, resolve, min_confidence: float) -> tuple[list[dict], str | None]:
    """``tool_call`` payloads for a plan, none run: each with ``point`` (a located target, or an
    element's centre), ``step``, ``expect`` and ``problem`` (why it has no point). Ends at done/ask,
    whose text is returned as the second value."""
    from types import SimpleNamespace

    from openskydive.planner.loop import resolve_targets
    out = []
    for i, ps in enumerate(steps, 1):
        a = ps.action
        if a.kind in ("done", "ask"):
            return out, a.text or a.kind
        point, problem = a.point, None
        if a.target or a.to_target:
            frame = getattr(obs, "frame", None)
            a2, problem, _ = resolve_targets(a, SimpleNamespace(frame=frame), resolve, min_confidence) \
                if frame is not None and resolve is not None else (a, "no frame or no engine", {})
            if not problem:
                a, point = a2, a2.point
        elif a.element:
            point = element_center(read_obs, a.element)
            if point is None:
                problem = "no bounds for the element"
        data = call_data(a, obs)
        data.update(preview=True, step=i, expect=ps.expect.describe(),
                    point=None if point is None else [round(point[0], 1), round(point[1], 1)], problem=problem)
        out.append(data)
    return out, None


def element_center(read_obs, element: str | None) -> tuple[float, float] | None:
    """Screen-point centre of a tree element, from the driver's details of the read that numbered it."""
    from .loop.point_click import center, element_bounds
    bounds, _ = element_bounds(read_obs, element)
    return None if bounds is None else center(bounds)


def _hooked_base():
    from .loop.task_run import TaskRun
    return TaskRun


class HookedTaskRun(_hooked_base()):
    """TaskRun whose every action goes through ``emit`` (tool_call / tool_result / tool_error) and
    ``authorize(title, code)``; the executor's own risky confirmation is satisfied by that answer."""

    def __init__(self, *a, emit: OnEvent | None = None, authorize: Authorize | None = None,
                 confirming: Callable[[bool], None] | None = None, confirm_timeout_s: float = 120.0,
                 wait_resumed: Callable[[], bool] | None = None, **k):
        super().__init__(*a, **k)
        self.emit = emit or (lambda kind, data: None)
        self.authorize = authorize
        self.confirming = confirming or (lambda is_open: None)
        self.confirm_timeout_s = confirm_timeout_s
        self.wait_resumed = wait_resumed or (lambda: True)

    def ask(self, title: str, code: str) -> tuple[bool, str]:
        """``authorize(title, code)`` with the run held: (allowed, why not)."""
        ex, box = self.executor, {}

        def call():
            try:
                box["ok"] = bool(self.authorize(title, code))
            except Exception as e:  # noqa: BLE001 - a broken hook refuses
                box["error"] = f"{type(e).__name__}: {e}"
        left = ex.pause_deadline()
        self.confirming(True)
        try:
            th = threading.Thread(target=call, name="authorize", daemon=True)
            th.start()
            end = time.monotonic() + self.confirm_timeout_s
            while th.is_alive() and ex.running and time.monotonic() < end:
                th.join(0.05)
        finally:
            self.confirming(False)
            ex.resume_deadline(left)
        if not ex.running:
            rep = ex.report
            return False, f"stopped while waiting for the answer ({rep.reason if rep else 'stopped'})"
        if th.is_alive():
            ex.stop("confirm_timeout", f"no answer within {self.confirm_timeout_s:g} s: {title}")
            return False, f"confirmation timed out after {self.confirm_timeout_s:g} s"
        if "error" in box:
            return False, f"authorize failed: {box['error']}"
        return box.get("ok", False), "declined"

    def execute(self, action: Action):
        if not self.wait_resumed():
            return {"ok": False, "detail": "refused: stopped while paused"}
        data = call_data(action, self.obs)
        why, (title, code) = data["risky"], (data["arguments"]["title"], data["arguments"]["code"])
        self.emit("tool_call", data)
        if self.authorize is None:
            allowed, no = why is None, "declined"
        else:
            allowed, no = self.ask(title, code)
        if not allowed:
            self.emit("tool_error", {"name": "computer", "error": "declined by the user" if no == "declined" else no})
            if no == "declined":
                return {"ok": False, "detail": f"refused: declined: {why or 'not authorized'}"}
            return {"ok": False, "detail": f"refused: {no}"}
        self.confirm = lambda a, w: True  # authorized above, once, for this very action
        t0 = time.perf_counter()
        out = super().execute(action)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        if out.get("ok"):
            self.emit("tool_result", {"name": "computer", "result": out.get("detail", ""), "ms": ms})
        else:
            self.emit("tool_error", {"name": "computer", "error": out.get("detail", "")})
        return out
