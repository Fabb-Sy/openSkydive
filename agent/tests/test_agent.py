"""Agent hooks: every action fires tool_call, passes authorize(title, code), then tool_result/tool_error;
risky steps are confirmed only through authorize; stop() from outside ends a plan."""

from __future__ import annotations

import re

from openskydive.actions import Action
from openskydive.agent import (CONFIRM_GRACE_S, Agent, HookedTaskRun, UserInput, action_code, action_title,
                              preview_steps)
from openskydive.executor.watch import ESC_KEYCODE, KEY_DOWN, InputEvent
from openskydive.executor import Executor, Rules
from openskydive.loop.plan_run import PlanRunner
from openskydive.loop.task_run import Scope
from openskydive.loop.windows import Window

from tests.loop.standin import FakeScreen, ScriptedEngine
from tests.loop.test_plan_run import FAST, PaintingDriver, S, scripted_planner
from tests.loop.test_task_run import REGION, SEL, FakeComputer

INPUT = re.compile(r"\.(click|type_text|press_key|scroll|drag)\(")  # what a host's input rule looks for


def build(plans, authorize=None, engine=None, on_call=None, time_limit_s=30, confirm_timeout_s=120.0, agent=None,
          owner=None):
    screen = FakeScreen(region=REGION, scale=(1.0, 1.0))
    screen.show()
    drv = PaintingDriver(screen, True, on_call)
    ex = Executor(drv, Rules(region=REGION, time_limit_s=time_limit_s, min_confidence=0)).start()
    scope = Scope(pid=42, name="Test", app_ref="Test", region=REGION)
    scope.refresh = lambda: False
    from openskydive.loop import guard as guard_mod
    wins = [Window(42, 1, 0, (90.0, 90.0, 100.0, 100.0))]
    scope.guard = lambda: guard_mod.WindowGuard(42, scope.region, windows=lambda: wins)
    events = []
    gate = UserInput(ex, log=lambda *a: None, owner=owner, pause=agent.pause if agent else None)
    tr = HookedTaskRun(FakeComputer(), ex, screen, scope, None, None, lambda a, w: False,
                       settle_quiet_s=0.01, log=lambda *a, **k: None,
                       emit=lambda kind, data: events.append((kind, data)), authorize=authorize,
                       confirming=gate.confirming, confirm_timeout_s=confirm_timeout_s,
                       wait_resumed=(lambda: agent._wait_resumed(ex)) if agent else None)
    tr.gate = gate
    planner = scripted_planner(plans)
    runner = PlanRunner(observe=tr.observe, plan=planner, execute=tr.execute, stream=screen,
                        stopped=tr.should_stop, timeouts=FAST, log=lambda *a, **k: None,
                        resolve=(lambda px, d: engine.locate(px, d)) if engine else None)
    runner.tr = tr
    return runner, planner, drv, ex, events


def test_every_action_is_announced_authorized_and_reported():
    asked = []
    eng = ScriptedEngine(lambda px: (30.0, 30.0, 0.2))
    plans = [[S(Action("click", element="5", reason="ok"), "screen_change"),
              S(Action("type", element="6", text="Ada", reason="name"), "region_change"),
              S(Action("click", target="the star", reason="star"), "region_change"),
              S(Action("key", text="tab", reason="next"), "none"),
              S(Action("done", text="finished", reason="d"))]]
    runner, planner, drv, ex, events = build(plans, authorize=lambda t, c: asked.append((t, c)) or True, engine=eng)
    assert runner.run("t").status == "done"
    calls = [d for k, d in events if k == "tool_call"]
    assert [k for k, _ in events] == ["tool_call", "tool_result"] * 4
    assert len(asked) == 4 and all(INPUT.search(c["arguments"]["code"]) for c in calls)
    codes = [c["arguments"]["code"] for c in calls]
    assert codes[0] == "app.element(5).click()"
    assert codes[1] == "app.element(6).focus(); computer.type_text('Ada')"
    assert codes[2] == "computer.click(at=(130, 130))"
    assert codes[3] == "computer.press_key('tab')"
    assert calls[0]["arguments"]["title"] == "Click button OK - ok" and calls[0]["risky"] is None


def test_risky_step_is_confirmed_once_through_authorize_and_refusal_is_reported():
    submit = Action("click", element="5", risky=True, reason="submit the form")
    seen = []
    runner, planner, drv, ex, events = build([[S(submit, "screen_change"), S(Action("done", text="ok", reason="d"))]],
                                             authorize=lambda t, c: seen.append(t) or True)
    assert runner.run("t").status == "done"
    assert seen == ["Click button OK - submit the form [risky: planner marked risky]"]
    assert drv.calls == [("element_click", (f"{SEL}#5", 1))]
    # Refused: nothing is sent, the host gets tool_error, the planner hears "declined".
    runner, planner, drv, ex, events = build([[S(submit, "screen_change")], [S(Action("ask", text="?", reason="q"))]],
                                             authorize=lambda t, c: False)
    runner.run("t")
    assert drv.calls == [] and events[-1][0] == "tool_error" and "declined" in planner.notes[1]
    # No hook: ordinary steps run, risky ones are refused.
    runner, planner, drv, ex, events = build([[S(Action("click", element="6", reason="x"), "screen_change"),
                                               S(submit, "screen_change")],
                                              [S(submit, "screen_change")], [S(Action("ask", text="?", reason="q"))]])
    runner.run("t")
    assert drv.calls == [("element_click", (f"{SEL}#6", 1))] and "declined" in planner.notes[2]


def test_stop_from_outside_ends_the_plan():
    agent = Agent(log=lambda *a, **k: None)
    holder = {}

    def on_first(name, a):
        agent._executor = holder["ex"]
        agent.stop()  # e.g. the host cancelled the task
    runner, planner, drv, ex, events = build([[S(Action("click", element="5", reason="a"), "screen_change"),
                                               S(Action("click", element="6", reason="b"), "none")]],
                                             authorize=lambda t, c: True, on_call=on_first)
    holder["ex"] = ex
    r = runner.run("t")
    assert r.status == "stopped" and len(drv.calls) == 1 and ex.report.reason == "external"


def test_code_and_title_for_every_kind():
    a = Action("scroll", point=(10, 20), dy=5, reason="more")
    assert action_code(a) == "computer.scroll('down', at=(10, 20), pages=0.5)"
    assert action_code(Action("drag", point=(1, 2), to_point=(3, 4))) == "computer.drag((1, 2), (3, 4))"
    assert action_code(Action("double_click", point=(5, 6))) == "computer.click(ClickOption(count=2), at=(5, 6))"
    assert action_code(Action("wait", seconds=2)) == "time.sleep(2)"
    assert action_title(Action("key", text="cmd+q", reason="quit"), why="key cmd+q quits the app") == \
        "Press cmd+q - quit [risky: key cmd+q quits the app]"


SUBMIT = Action("click", element="5", risky=True, reason="submit the form")


def _ev(type_, key=None):
    return InputEvent(type_, 0, 0, 300.0, 600.0, 0, 0, key)


def _feed(gate):
    """Hardware events through the real classifier (as InputWatch does), then the gate."""
    from openskydive.executor.watch import Classifier
    c = Classifier()
    return lambda ev: gate(ev) if c(ev) == "user" else None


def test_answering_a_confirmation_with_the_mouse_does_not_stop_the_run():
    # The 19:20 compare run: the user moved the mouse to the terminal to answer y/N and the run
    # stopped (user_input, mouse_moved) before the confirmed Submit could run.
    box = {}

    def authorize(title, code):
        box["gate"](_ev(5))  # mouse_moved on the way to the prompt
        box["gate"](_ev(1))  # left_down on the terminal
        box["gate"](_ev(KEY_DOWN, key=16))  # 'y'
        box["gate"](_ev(KEY_DOWN, key=36))  # Return
        return True
    runner, planner, drv, ex, events = build([[S(SUBMIT, "screen_change"), S(Action("done", text="ok", reason="d"))]],
                                             authorize=authorize)
    box["gate"] = _feed(runner.tr.gate)
    box["gate"](_ev(5))  # outside a confirmation the mouse still stops ...
    assert not ex.running and ex.report.reason == "user_input"
    runner, planner, drv, ex, events = build([[S(SUBMIT, "screen_change"), S(Action("done", text="ok", reason="d"))]],
                                             authorize=authorize)
    box["gate"] = _feed(runner.tr.gate)
    assert runner.run("t").status == "done"
    assert drv.calls == [("element_click", (f"{SEL}#5", 1))] and ex.running
    assert runner.tr.gate.ignored == 2  # the two mouse events; 'y' and Return are not user input at all
    # ... and within the grace after the answer it does not; after the grace it does.
    gate = runner.tr.gate
    gate.quiet_until = gate.clock() + CONFIRM_GRACE_S
    gate(_ev(5))
    assert ex.running
    gate.quiet_until = 0.0
    gate(_ev(5))
    assert not ex.running and ex.report.reason == "user_input"


def test_esc_during_a_confirmation_still_stops():
    box = {}

    def authorize(title, code):
        box["gate"](_ev(KEY_DOWN, key=ESC_KEYCODE))
        return True
    runner, planner, drv, ex, events = build([[S(SUBMIT, "screen_change")]], authorize=authorize)
    box["gate"] = _feed(runner.tr.gate)
    r = runner.run("t")
    assert r.status == "stopped" and drv.calls == [] and ex.report.reason == "user_input"
    assert "stopped while waiting for the answer (user_input)" in r.text


def test_time_limit_is_held_while_the_user_answers():
    # The 18:51 compare run: the 180 s limit ran out while the prompt waited; the answer then hit a
    # stopped executor (refused: not_running).
    import time
    runner, planner, drv, ex, events = build([[S(SUBMIT, "screen_change"), S(Action("done", text="ok", reason="d"))]],
                                             authorize=lambda t, c: time.sleep(1.2) or True, time_limit_s=1.0)
    assert runner.run("t").status == "done"
    assert drv.calls == [("element_click", (f"{SEL}#5", 1))]


def test_unanswered_confirmation_times_out_with_a_clear_status():
    import threading
    never = threading.Event()
    runner, planner, drv, ex, events = build([[S(SUBMIT, "screen_change")]],
                                             authorize=lambda t, c: never.wait(), confirm_timeout_s=0.2)
    r = runner.run("t")
    assert r.status == "stopped" and drv.calls == []
    assert ex.report.reason == "confirm_timeout" and r.text == "stopped: refused: confirmation timed out after 0.2 s"
    assert events[-1] == ("tool_error", {"name": "computer", "error": "confirmation timed out after 0.2 s"})
    never.set()


class _Details:
    """A driver read whose element details carry bounds (as computer_use's read_details does)."""

    def __init__(self, bounds):
        self.bounds = bounds

    def read_details(self, element):
        b = self.bounds.get(element)
        from types import SimpleNamespace
        return SimpleNamespace(text=f'{{"geometry.bounds": {{"x": {b[0]}, "y": {b[1]}, "width": {b[2]}, '
                                    f'"height": {b[3]}}}}}' if b else "{}")


def test_preview_reports_every_step_with_a_point_and_runs_nothing():
    eng = ScriptedEngine(lambda px: (30.0, 30.0, 0.2))
    runner, planner, drv, ex, events = build([[S(Action("done", text="x", reason="d"))]], engine=eng)
    obs = runner.tr.observe()
    steps = [S(Action("click", element="5", reason="AC"), "screen_change"),
             S(Action("click", target="the star", reason="star"), "region_change"),
             S(Action("type", element="6", text="Ada", reason="name"), "region_change"),
             S(Action("click", element="9", reason="no bounds"), "none"),
             S(Action("click", element="7", risky=True, reason="submit"), "screen_change"),
             S(Action("done", text="submitted", reason="d")),
             S(Action("click", element="5", reason="after done"), "none")]
    out, end = preview_steps(steps, obs, _Details({5: (100, 200, 40, 20), 6: (100, 240, 200, 24), 7: (10, 10, 4, 4)}),
                             lambda px, d: eng.locate(px, d), 0.1)
    assert drv.calls == [] and end == "submitted"
    assert [d["point"] for d in out] == [[120.0, 210.0], [130.0, 130.0], [200.0, 252.0], None, [12.0, 12.0]]
    assert out[3]["problem"] == "no bounds for the element"
    assert out[4]["risky"] == "planner marked risky" and out[4]["arguments"]["title"].endswith("[risky: planner marked risky]")
    assert [d["step"] for d in out] == [1, 2, 3, 4, 5] and all(d["preview"] for d in out)
    assert out[1]["arguments"]["code"] == "computer.click(at=(130, 130))"
    # An unconfident target has no point and says why.
    out, _ = preview_steps([S(Action("click", target="ghost", reason="g"), "none")], obs, None,
                           lambda px, d: (30.0, 30.0, 0.05), 0.1)
    assert out[0]["point"] is None and "confidence" in out[0]["problem"]


def test_host_owned_input_pauses_and_resume_continues():
    import threading
    import time
    agent = Agent()
    seen = []

    def owner(ev):
        seen.append(ev["kind"])
        return None  # pause

    box = {}
    plans = [[S(Action("click", element="5", reason="a"), "screen_change"),
              S(Action("click", element="6", reason="b"), "screen_change"),
              S(Action("done", text="ok", reason="d"))]]

    def on_call(name, args):
        if len(box.setdefault("calls", [])) == 0:
            box["gate"](_ev(5))  # the user moves the mouse during the first click
            threading.Timer(0.3, agent.resume).start()
        box["calls"].append(time.perf_counter())
    runner, planner, drv, ex, events = build(plans, on_call=on_call, agent=agent, owner=owner, time_limit_s=0.25)
    box["gate"] = _feed(runner.tr.gate)
    t0 = time.perf_counter()
    assert runner.run("t").status == "done"
    assert seen == ["mouse_moved"] and ex.running and len(drv.calls) == 2
    assert box["calls"][1] - t0 >= 0.3  # the second click waited for resume(); the time limit was held
    # "stop" from the owner stops; "continue" ignores.
    runner, planner, drv, ex, events = build(plans, agent=Agent(), owner=lambda ev: "continue")
    runner.tr.gate(_ev(5))
    assert ex.running
    runner.tr.gate.owner = lambda ev: "stop"
    runner.tr.gate(_ev(5))
    assert not ex.running and ex.report.reason == "user_input"


def test_stop_wakes_a_paused_run():
    import threading
    agent = Agent()
    agent.pause()
    runner, planner, drv, ex, events = build([[S(Action("click", element="5", reason="a"), "screen_change")]],
                                             agent=agent)
    threading.Timer(0.2, lambda: (ex.stop("external"), agent.resume())).start()
    r = runner.run("t")
    assert r.status == "stopped" and drv.calls == []


def test_engine_loads_once_per_agent(monkeypatch):
    from openskydive.loop import engines
    loads = []

    class Eng:
        def locate(self, px, d):
            return (1.0, 2.0, 0.5)
    monkeypatch.setattr(engines, "load_engine", lambda name, opts: loads.append(name) or Eng())
    agent = Agent(engine="gui-actor")  # named: the default depends on the platform
    assert agent.locate(None, "a") == (1.0, 2.0, 0.5)
    agent.load_engine()
    assert agent.locate(None, "b") == (1.0, 2.0, 0.5) and loads == ["gui-actor"]
    shared = Eng()
    other = Agent(locator=shared)
    assert other.locate(None, "c") == (1.0, 2.0, 0.5) and loads == ["gui-actor"]
