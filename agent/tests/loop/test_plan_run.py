"""Plan mode: fake planner, fake driver that repaints a fake screen, scripted engine, real Executor."""

from __future__ import annotations

import dataclasses

from openskydive.actions import Action
from openskydive.executor import Executor, Rules
from openskydive.loop import plan_run
from openskydive.loop.plan_run import PlanRunner
from openskydive.loop.task_run import Scope, TaskRun, make_confirm
from openskydive.loop.windows import Window
from openskydive.planner.plan import Expect, PlanDecision, PlanStep, validate_plan
from openskydive.planner.observe import make_observation

from .standin import FakeScreen, ScriptedEngine
from .test_task_run import REGION, SEL, TREE, FakeComputer

FAST = {"region_change": 0.3, "screen_change": 0.3, "tree_text": 0.3, "none": 0.0}


class PaintingDriver:
    """Each action paints a 16x16 block on the screen (where it clicked, else at a fixed place)."""

    def __init__(self, screen: FakeScreen, paint=True, on_call=None):
        self.screen, self.paint, self.on_call = screen, paint, on_call
        self.calls = []

    def _paint(self, x=None, y=None):
        if not self.paint:
            return
        px = int(x - REGION[0]) if x is not None else 4
        py = int(y - REGION[1]) if y is not None else 40
        v = (len(self.calls) * 37) % 200 + 50
        self.screen.pixels[max(0, py - 8):py + 8, max(0, px - 8):px + 8, :3] = v
        self.screen.show()

    def __getattr__(self, name):
        def call(*a):
            self.calls.append((name, a))
            if self.on_call:
                self.on_call(name, a)
            self._paint(*(a[:2] if name in ("click", "double_click") else ()))
        return call


def scripted_planner(plans):
    """``plans``: list of step lists; records each call's note."""
    it = iter(plans)
    notes = []

    def plan(task, obs, history, note=""):
        notes.append(note)
        steps = []
        for s in next(it):
            a = s.action
            if a.element and "#" not in a.element:
                a = dataclasses.replace(a, element=obs.element_id(a.element))
            steps.append(PlanStep(a, s.expect))
        return PlanDecision(steps, latency_ms=1.0)
    plan.notes = notes
    return plan


def make(plans, engine=None, paint=True, confirm_answer=None, on_call=None, windows=None):
    screen = FakeScreen(region=REGION, scale=(1.0, 1.0))
    screen.show()
    drv = PaintingDriver(screen, paint, on_call)
    ex = Executor(drv, Rules(region=REGION, time_limit_s=30, min_confidence=0)).start()
    scope = Scope(pid=42, name="Test", app_ref="Test", region=REGION)
    wins = [Window(42, 1, 0, (90.0, 90.0, 100.0, 100.0))]
    from openskydive.loop import guard as guard_mod
    scope.guard = lambda: guard_mod.WindowGuard(42, scope.region, windows=lambda: wins)
    scope.refresh = lambda: False  # region stays fixed in tests
    asked = []
    tr = TaskRun(FakeComputer(), ex, screen, scope, None, None,
                 make_confirm(lambda: asked.append(1) or confirm_answer, log=lambda *a, **k: None),
                 settle_quiet_s=0.01, log=lambda *a, **k: None)
    planner = scripted_planner(plans)
    resolve = (lambda px, d: engine.locate(px, d)) if engine else None
    runner = PlanRunner(observe=tr.observe, plan=planner, execute=tr.execute, stream=screen,
                        stopped=tr.should_stop, resolve=resolve, read_tree=lambda: TREE,
                        app_windows=windows, timeouts=FAST, log=lambda *a, **k: None)
    return runner, planner, drv, ex, asked


def S(action, kind="none", text=None):
    return PlanStep(action, Expect(kind, text))


def test_plan_runs_without_planner_calls_between_steps():
    eng = ScriptedEngine(lambda px: (30.0, 30.0, 0.2))
    plan = [S(Action("click", element="5", reason="a"), "screen_change"),
            S(Action("type", element="6", text="Ada", reason="b"), "region_change"),
            S(Action("click", target="the star", reason="c"), "region_change"),
            S(Action("key", text="tab", reason="d"), "none"),
            S(Action("done", text="finished", reason="e"))]
    runner, planner, drv, ex, _ = make([plan], engine=eng)
    r = runner.run("t")
    assert r.status == "done", [s.result for s in r.steps]
    assert runner.planner_calls == 1 and len(planner.notes) == 1
    assert [c[0] for c in drv.calls] == ["element_click", "element_type", "click", "press_key"]
    assert drv.calls[2][1] == (130.0, 130.0)  # pixel (30, 30) continuous -> point in the region
    assert eng.calls == 1  # only the target step is located


def test_plan_finished_returns_to_planner():
    runner, planner, drv, *_ = make([[S(Action("click", element="5", reason="a"), "screen_change")],
                                     [S(Action("done", text="ok", reason="d"))]])
    r = runner.run("t")
    assert r.status == "done" and runner.planner_calls == 2
    assert "plan is finished" in planner.notes[1]


def test_expect_that_does_not_hold_returns_to_planner_and_skips_the_rest():
    runner, planner, drv, *_ = make([[S(Action("click", element="5", reason="a"), "screen_change"),
                                      S(Action("click", element="6", reason="b"), "none")],
                                     [S(Action("ask", text="?", reason="q"))]], paint=False)
    r = runner.run("t")
    assert r.status == "ask" and [c[0] for c in drv.calls] == ["element_click"]
    assert "check failed" in planner.notes[1] and "did not hold" in planner.notes[1]


def test_tree_text_expect_reads_the_tree():
    runner, planner, drv, *_ = make([[S(Action("click", element="5", reason="a"), "tree_text", "Name"),
                                      S(Action("done", text="ok", reason="d"))]])
    r = runner.run("t")
    assert r.status == "done", [s.result for s in r.steps]
    runner2, planner2, *_ = make([[S(Action("click", element="5", reason="a"), "tree_text", "84")],
                                  [S(Action("ask", text="?", reason="q"))]])
    assert runner2.run("t").status == "ask" and "tree shows '84'" in planner2.notes[1]


def test_unconfident_or_missing_target_is_not_clicked():
    for answer in [(30.0, 30.0, 0.02), None]:
        eng = ScriptedEngine(lambda px: answer) if answer else type(
            "E", (), {"calls": 0, "locate": lambda self, px, d: None})()
        runner, planner, drv, *_ = make([[S(Action("click", target="the star", reason="a"), "region_change")],
                                         [S(Action("ask", text="?", reason="q"))]], engine=eng)
        r = runner.run("t")
        assert drv.calls == [] and r.status == "ask"
        assert "could not be placed" in planner.notes[1]


def test_large_change_on_a_local_step_is_unexplained():
    eng = ScriptedEngine(lambda px: (30.0, 30.0, 0.2))

    def flood(name, a):
        drv_ref[0].screen.pixels[:, :, :3] = 99  # a dialog covers the window
    runner, planner, drv, *_ = make([[S(Action("click", target="x", reason="a"), "region_change"),
                                      S(Action("click", element="5", reason="b"), "none")],
                                     [S(Action("ask", text="?", reason="q"))]], engine=eng, on_call=flood)
    drv_ref = [drv]
    r = runner.run("t")
    assert [c[0] for c in drv.calls] == ["click"] and r.status == "ask"
    assert "of the window changed" in planner.notes[1]


def test_new_window_is_unexplained():
    count = iter([1, 2, 2, 2])
    runner, planner, drv, *_ = make([[S(Action("click", element="5", reason="a"), "region_change"),
                                      S(Action("click", element="6", reason="b"), "none")],
                                     [S(Action("ask", text="?", reason="q"))]], windows=lambda: next(count))
    runner.run("t")
    assert len(drv.calls) == 1 and "new window" in planner.notes[1]


def test_risky_step_inside_a_plan_waits_for_a_fresh_plan_and_confirmation():
    submit = Action("click", element="5", risky=True, reason="submit")
    plans = [[S(Action("type", element="6", text="Ada", reason="a"), "region_change"), S(submit, "screen_change")],
             [S(submit, "screen_change"), S(Action("done", text="ok", reason="d"))]]
    runner, planner, drv, ex, asked = make(plans, confirm_answer="y")
    r = runner.run("t")
    assert r.status == "done", [s.result for s in r.steps]
    assert "paused before the risky step 2" in planner.notes[1]
    assert asked == [1] and [c[0] for c in drv.calls] == ["element_type", "element_click"]
    # Declined: nothing is clicked and the planner hears about it.
    runner, planner, drv, ex, asked = make([[S(submit, "screen_change")], [S(Action("ask", text="?", reason="q"))]],
                                           confirm_answer=None)
    runner.run("t")
    assert drv.calls == [] and "declined" in planner.notes[1]


def test_user_stop_during_a_plan_stops_everything():
    holder = {}

    def stop_on_first(name, a):
        holder["ex"].stop("user_input", "mouse_moved")
    plans = [[S(Action("click", element="5", reason="a"), "screen_change"),
              S(Action("click", element="6", reason="b"), "none")]]
    runner, planner, drv, ex, _ = make(plans, on_call=stop_on_first)
    holder["ex"] = ex
    r = runner.run("t")
    assert r.status == "stopped" and len(drv.calls) == 1 and runner.planner_calls == 1


def test_validate_plan_reuses_action_rules():
    obs = make_observation(TREE)
    steps = validate_plan({"steps": [
        {"kind": "click", "element": "5", "target": None, "to_target": None, "text": None, "dx": None, "dy": None,
         "seconds": None, "risky": False, "reason": "x", "expect": {"kind": "region_change", "text": None}},
        {"kind": "done", "element": None, "target": None, "to_target": None, "text": "ok", "dx": None, "dy": None,
         "seconds": None, "risky": False, "reason": "x", "expect": {"kind": "none", "text": None}},
        {"kind": "key", "element": None, "target": None, "to_target": None, "text": "tab", "dx": None, "dy": None,
         "seconds": None, "risky": False, "reason": "after done: dropped", "expect": {"kind": "none", "text": None}},
    ]}, obs)
    assert [s.action.kind for s in steps] == ["click", "done"] and steps[0].action.element == f"{SEL}#5"
    import pytest
    from openskydive.planner import InvalidAction
    with pytest.raises(InvalidAction, match="step 1"):
        validate_plan({"steps": [{"kind": "click", "element": "99", "target": None, "to_target": None, "text": None,
                                  "dx": None, "dy": None, "seconds": None, "risky": False, "reason": "x",
                                  "expect": {"kind": "none", "text": None}}]}, obs)
    assert plan_run.MIN_CONFIDENCE > 0
