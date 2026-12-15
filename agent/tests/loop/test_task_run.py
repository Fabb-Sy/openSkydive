"""run task wiring: fake model, fake driver, scripted engine, real Executor and step loop."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from openskydive.actions import Action
from openskydive.executor import Executor, Rules
from openskydive.loop.task_run import Scope, TaskRun, make_confirm
from openskydive.loop.windows import Window
from openskydive.planner import run_task
from openskydive.planner.planner import Decision
from openskydive.streams import Frame

from .standin import FakeScreen, ScriptedEngine

REGION = (100.0, 100.0, 64.0, 64.0)
SEL = "instance:ABC:7"
TREE = f"Window 0: \"Test\"; computer.app('{SEL}').read(window=0).\n0 standard window Test\n\t5 button OK\n\t6 文本栏 Name\n"


class FakeComputer:
    def app(self, ref):
        return SimpleNamespace(read=lambda view: SimpleNamespace(text=TREE))


class FakeDriver:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a: self.calls.append((name, a))


def scripted_plan(actions):
    it = iter(actions)

    def plan(task, obs, history):  # like Planner.validate: tree number -> "<selector>#<number>"
        import dataclasses
        a = next(it)
        if a.element and "#" not in a.element:
            a = dataclasses.replace(a, element=obs.element_id(a.element))
        return Decision(a, latency_ms=1.0)
    return plan


def make_run(actions, confirm_answer=None, engine=None, windows=None):
    drv = FakeDriver()
    ex = Executor(drv, Rules(region=REGION, time_limit_s=30, min_confidence=0)).start()
    screen = FakeScreen(region=REGION, scale=(1.0, 1.0))
    screen.pixels[10:20, 40:50] = 255
    screen.show()
    scope = Scope(pid=42, name="Test", app_ref="Test", region=REGION)
    wins = windows if windows is not None else [Window(42, 1, 0, (90.0, 90.0, 100.0, 100.0))]
    import openskydive.loop.task_run as tr_mod
    orig = tr_mod.front_window
    tr_mod.front_window = lambda pid: None  # region stays fixed in tests
    asked = []
    tr = TaskRun(FakeComputer(), ex, screen, scope, None, scripted_plan(actions),
                 make_confirm(lambda: asked.append(1) or confirm_answer, log=lambda *a, **k: None),
                 settle_quiet_s=0.01, log=lambda *a, **k: None)
    # Guard against a fake window list.
    from openskydive.loop import guard as guard_mod
    scope.guard = lambda: guard_mod.WindowGuard(42, scope.region, windows=lambda: wins)
    resolve = None
    if engine is not None:
        resolve = lambda px, desc: engine.locate(px, desc)  # noqa: E731
    r = run_task("t", observe=tr.observe, plan=tr.plan, execute=tr.execute, resolve=resolve,
                 should_stop=tr.should_stop, max_steps=10, min_confidence=0.0)
    tr_mod.front_window = orig
    return r, drv, ex, asked


def test_element_and_point_actions_reach_the_driver_in_scope():
    eng = ScriptedEngine(lambda px: (45.0, 15.0, 0.1))
    r, drv, ex, _ = make_run([Action("click", element="5", reason="ok"),
                              Action("type", element="6", text="Ada", reason="name"),
                              Action("click", target="the white square", reason="pixels"),
                              Action("done", text="finished", reason="done")], engine=eng)
    assert r.status == "done", r.steps
    names = [c[0] for c in drv.calls]
    assert names == ["element_click", "element_type", "click"]
    assert drv.calls[0][1] == (f"{SEL}#5", 1)
    # Pixel (45, 15) continuous -> screen point inside the region.
    assert drv.calls[2][1] == (145.0, 115.0)


def test_element_from_another_app_is_refused():
    r, drv, ex, _ = make_run([Action("click", element="5", reason="x"), Action("done", text="d", reason="d")])
    tr_exec = r  # first step went through; now feed a foreign selector directly
    from openskydive.loop.task_run import TaskRun as _T  # noqa: F401
    drv2 = FakeDriver()
    ex2 = Executor(drv2, Rules(region=REGION, time_limit_s=30)).start()
    tr = TaskRun(FakeComputer(), ex2, None, Scope(42, "Test", "Test", REGION, selector=SEL), None, None,
                 lambda a, w: False, log=lambda *a, **k: None)
    out = tr.execute(Action("click", element="instance:OTHER:9#5", reason="x"))
    assert not out["ok"] and "out_of_scope" in out["detail"] and drv2.calls == []
    assert tr_exec.status == "done"


def test_point_outside_the_window_stops_and_other_window_on_top_refuses():
    r, drv, ex, _ = make_run([Action("click", target="far away", reason="x"), Action("done", text="d", reason="d")],
                             engine=ScriptedEngine(lambda px: (500.0, 500.0, 0.2)))
    assert drv.calls == [] and ex.report.reason == "region_violation"
    other = [Window(9, 3, 0, (0.0, 0.0, 1000.0, 1000.0)), Window(42, 1, 0, (90.0, 90.0, 100.0, 100.0))]
    r, drv, ex, _ = make_run([Action("click", element="5", reason="x"), Action("done", text="d", reason="d")],
                             windows=other)
    assert drv.calls == [] and ex.report.reason == "window_guard"  # element actions are guarded too


def test_risky_step_asks_and_defaults_to_no():
    acts = [Action("click", element="5", risky=True, reason="submit"), Action("done", text="d", reason="d")]
    r, drv, ex, asked = make_run(acts, confirm_answer=None)
    assert asked and drv.calls == [] and "declined" in r.steps[0].result
    r, drv, ex, asked = make_run(acts, confirm_answer="y")
    assert drv.calls == [("element_click", (f"{SEL}#5", 1))]


def test_user_stop_ends_the_run():
    drv = FakeDriver()
    ex = Executor(drv, Rules(region=REGION, time_limit_s=30)).start()
    scope = Scope(42, "Test", "Test", REGION)

    def plan(task, obs, history):
        ex.stop("user_input", "mouse_moved")  # the user moves the mouse while the model thinks
        return Decision(Action("click", element="5", reason="x"))
    tr = TaskRun(FakeComputer(), ex, None, scope, None, plan, lambda a, w: True, log=lambda *a, **k: None)
    r = run_task("t", observe=tr.observe, plan=tr.plan, execute=tr.execute, should_stop=tr.should_stop, max_steps=5)
    assert r.status == "stopped" and drv.calls == []


# ---- a tree header with no selector (driver 8f79c0b, Calculator started again: runs B-calc-2/3) ----

BARE = "App: \"Test\".\nCurrent window: unknown\n0 standard window Test\n\t5 button OK\n\t6 文本栏 Name\n"


def bare_run(trees, app_for=True):
    """A TaskRun whose driver returns ``trees`` in turn (the last one again after that)."""
    reads, handles = iter(trees), []

    def app(ref):
        handles.append(ref)
        return SimpleNamespace(read=lambda view: SimpleNamespace(text=next(reads, trees[-1])))

    drv = FakeDriver()
    ex = Executor(drv, Rules(region=REGION, time_limit_s=30)).start()
    scope = Scope(42, "Test", "Test", REGION)
    scope.guard = lambda: SimpleNamespace(check=lambda pts: None)
    import openskydive.loop.task_run as tr_mod
    orig, tr_mod.front_window = tr_mod.front_window, lambda pid: None
    tr = TaskRun(SimpleNamespace(app=app), ex, None, scope, None, None, lambda a, w: True,
                 app_for=app if app_for else None, log=lambda *a, **k: None)
    return tr, drv, handles, lambda: setattr(tr_mod, "front_window", orig)


def test_header_without_selector_still_gives_usable_element_ids():
    for app_for in (True, False):
        tr, drv, handles, undo = bare_run([BARE], app_for=app_for)
        try:
            obs = tr.observe()
            assert tr.scope.selector == "Test" and obs.element_id("5") == "Test#5"
            out = tr.execute(Action("click", element=obs.element_id("5"), reason="ok"))
        finally:
            undo()
        assert out["ok"], out
        assert drv.calls == [("element_click", ("Test#5", 1))]
        assert set(handles) == {"Test"}  # every read goes through the handle the ids name


def test_ids_keep_the_scope_selector_when_a_later_header_names_another():
    tr, drv, handles, undo = bare_run([BARE, BARE, TREE])
    try:
        tr.observe()
        obs = tr.observe()  # this header carries the driver's own selector; the read handle is still "Test"
    finally:
        undo()
    assert obs.selector == "Test" and obs.element_id("5") == "Test#5"
    assert tr.execute(Action("click", element="Test#5", reason="ok"))["ok"]
    assert not tr.execute(Action("click", element=f"{SEL}#5", reason="x"))["ok"]  # not read through that handle


def test_app_known_by_number_only_gets_no_made_up_selector():
    assert Scope(42, "Test", 3, REGION).fallback_selector() == ""
