"""Choosing the task's window when the app has several (across processes), and the scope, guard and
stream region following the chosen window."""

from __future__ import annotations

from openskydive.agent import Agent
from openskydive.loop import app_windows as aw
from openskydive.loop import task_run
from openskydive.loop.app_windows import AppWindow, WindowChooser, choose_window, list_app_windows, match_by_words
from openskydive.loop.guard import WindowGuard
from openskydive.loop.task_run import Scope
from openskydive.loop.windows import Window
from openskydive.planner.model import Reply

# Front to back: the user's Chrome (pid 10, two windows), a second Chrome instance (pid 20, the
# test form behind), another app (pid 30), and a Chrome popup on a higher layer.
WINDOWS = [Window(10, 101, 0, (0.0, 0.0, 900.0, 700.0)),
           Window(30, 301, 0, (950.0, 0.0, 400.0, 400.0)),
           Window(10, 102, 0, (40.0, 40.0, 900.0, 700.0)),
           Window(20, 201, 0, (80.0, 60.0, 760.0, 920.0)),
           Window(20, 202, 0, (120.0, 90.0, 700.0, 800.0))]
NAMES = {10: "Google Chrome", 20: "Google Chrome", 30: "Mail"}
TITLES = {101: "openSkydive - GitHub", 102: "Inbox - Gmail", 201: "Planner test page", 202: "Distractor notes",
          301: "Secret mail subject"}


def listed(asked=None):
    def titles(pids):
        if asked is not None:
            asked.append(set(pids))
        return {n: t for n, t in TITLES.items() if any(w.number == n and w.pid in pids for w in WINDOWS)}
    return list_app_windows("Google Chrome", NAMES.get, windows=lambda: WINDOWS, titles=titles)


def test_lists_every_window_of_the_app_across_processes_and_reads_no_other_titles():
    asked = []
    wins = listed(asked)
    assert [(w.pid, w.number, w.title, w.front) for w in wins] == [
        (10, 101, "openSkydive - GitHub", True), (10, 102, "Inbox - Gmail", False),
        (20, 201, "Planner test page", False), (20, 202, "Distractor notes", False)]
    assert asked == [{10, 20}]  # Mail's titles are never read


def test_words_of_the_task_pick_one_window_without_a_planner_call():
    wins = listed()
    assert match_by_words("Archive the newest mail in Gmail", wins, "Google Chrome").number == 102
    assert match_by_words("Fill the planner test form", wins, "Google Chrome").number == 201
    # The app's own name and common task words do not count; several or no hits: no choice.
    assert match_by_words("In the form in the Google Chrome window, type the name Ada, pick Banana, light the star, "
                          "then submit the form.", wins, "Google Chrome") is None
    assert match_by_words("compare the notes with GitHub", wins, "Google Chrome") is None
    ch = choose_window("Archive the newest mail in Gmail", "Google Chrome", wins,
                       chooser=lambda *a: (_ for _ in ()).throw(AssertionError("no planner call")))
    assert ch.how == "words" and ch.window.number == 102 and ch.calls == 0
    assert choose_window("anything", "Google Chrome", wins[:1], None).how == "only"


class FakeModel:
    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def __call__(self, system, tools, messages):
        self.seen.append((system, tools, messages))
        return Reply(content=[], tool_calls=[("c1", "choose_window", self.answer)], latency_ms=5.0,
                     usage={"input_tokens": 50})


def test_planner_chooses_from_titles_alone():
    wins = listed()
    m = FakeModel({"window": 3, "question": ""})
    task = "In the form in the Google Chrome window, type the name Ada, pick Banana, light the star, then submit the form."
    ch = choose_window(task, "Google Chrome", wins, WindowChooser(m))
    assert ch.how == "planner" and ch.window.number == 201 and ch.calls == 1
    (_, tools, messages), = m.seen
    assert [t["name"] for t in tools] == ["choose_window"]
    content = messages[0]["content"]
    assert [c["type"] for c in content] == ["text"]  # no screenshot, no tree
    text = content[0]["text"]
    assert "1. openSkydive - GitHub (in front)" in text and "3. Planner test page" in text
    assert "Secret mail subject" not in text  # other apps are not listed
    # Window 0 (or nonsense): ask the user.
    ch = choose_window(task, "Google Chrome", wins, WindowChooser(FakeModel({"window": 0, "question": "Which one?"})))
    assert ch.window is None and ch.how == "ask" and ch.question == "Which one?"
    ch = choose_window(task, "Google Chrome", wins, WindowChooser(FakeModel({"window": 9, "question": ""})))
    assert ch.window is None


def test_raise_activates_the_process_then_uses_the_window_menu_through_the_driver():
    target = listed()[2]  # pid 20's front window, behind pid 10's windows
    order = list(WINDOWS)
    calls = []

    def activate(pid):
        calls.append(("activate", pid))
        order.insert(0, order.pop(3))  # pid 20's front window comes forward
        return None
    menu = lambda *a: (_ for _ in ()).throw(AssertionError("no menu needed"))  # noqa: E731
    assert aw.raise_window(target, "Google Chrome", computer=object(), windows=lambda: order,
                           activate=activate, menu_raise=menu) is None
    assert calls == [("activate", 20)] and order[0].number == 201

    # The chosen window is behind another window of its own process: activating is not enough,
    # its entry in the app's window menu is pressed through the driver.
    other = listed()[3]  # 202, behind 201 in pid 20
    order = [WINDOWS[3], WINDOWS[4]]

    def menu_raise(computer, app, title):
        calls.append(("menu", app, title))
        order.reverse()
        return None
    assert aw.raise_window(other, "Google Chrome", computer="C", windows=lambda: order,
                           activate=lambda pid: None, menu_raise=menu_raise) is None
    assert calls[-1] == ("menu", "Google Chrome", "Distractor notes")

    # Nothing brings it forward: a clear reason, never a silent carry-on.
    stuck = lambda: [WINDOWS[3], WINDOWS[4]]  # noqa: E731
    assert aw.raise_window(other, "Google Chrome", computer="C", windows=stuck, activate=lambda pid: None,
                           menu_raise=lambda *a: None, timeout=0.1) \
        == "window 'Distractor notes' did not come to the front"
    assert aw.raise_window(other, "Google Chrome", computer="C", windows=stuck, activate=lambda pid: None,
                           menu_raise=lambda *a: "no menu lists it") == "no menu lists it"
    assert "no driver" in aw.raise_window(other, "Google Chrome", computer=None, windows=stuck,
                                          activate=lambda pid: None, timeout=0.1)


def test_the_agent_never_calls_accessibility_itself():
    """Every privileged act goes through the CUA driver, which holds the grants: the agent's own
    process (the bridge's Python, which has no Accessibility grant) must not call the AX API."""
    import pathlib
    import re
    root = pathlib.Path(aw.__file__).resolve().parents[1]
    banned = re.compile(r"\bAX(?:UIElement\w*|IsProcessTrusted\w*|ValueGetValue)\b|kAXRaiseAction|\"AXRaise\"")
    hits = [f"{f.relative_to(root)}:{n}" for f in root.rglob("*.py")
            for n, line in enumerate(f.read_text().splitlines(), 1) if banned.search(line)]
    assert hits == []


def test_guard_requires_the_chosen_window_not_just_the_process():
    region = (80.0, 60.0, 760.0, 920.0)
    chosen_front = [Window(20, 201, 0, region), Window(20, 202, 0, (120.0, 90.0, 700.0, 800.0))]
    g = WindowGuard(20, region, windows=lambda: chosen_front, window=201)
    assert g.check([(400.0, 400.0)]) is None
    # The same process's other window in front: refused (by pid alone it would pass).
    other_front = list(reversed(chosen_front))
    g = WindowGuard(20, region, windows=lambda: other_front, window=201)
    assert "expected window 201" in g.check([(400.0, 400.0)])
    assert WindowGuard(20, region, windows=lambda: other_front).check([(400.0, 400.0)]) is None
    # The app's own popup over the chosen window (a higher layer) is fine.
    popup = [Window(20, 999, 101, (300.0, 300.0, 200.0, 200.0))] + chosen_front
    assert WindowGuard(20, region, windows=lambda: popup, window=201).check([(400.0, 400.0)]) is None


def test_scope_follows_the_chosen_window(monkeypatch):
    ws = list(WINDOWS)
    monkeypatch.setattr(task_run, "on_screen_windows", lambda: ws)
    s = Scope(pid=20, name="Google Chrome", app_ref="x", region=(80.0, 60.0, 760.0, 920.0), window=201)
    assert s.refresh() is False
    ws[3] = Window(20, 201, 0, (200.0, 100.0, 760.0, 920.0))  # the chosen window moved
    assert s.refresh() is True and s.region == (200.0, 100.0, 760.0, 920.0)
    assert s.guard().window == 201
    ws[4] = Window(20, 202, 0, (0.0, 0.0, 500.0, 500.0))  # another window of the app moved: not followed
    assert s.refresh() is False


def test_agent_chooses_raises_and_asks(monkeypatch):
    wins = listed()
    raised = []
    monkeypatch.setattr(aw, "list_app_windows", lambda name, app_name_of, computer=None, titles=None: wins)
    monkeypatch.setattr(aw, "raise_window", lambda w, app, computer=None: raised.append(w.number))
    closed = []
    import openskydive.executor.driver as drv
    monkeypatch.setattr(drv, "CuaDriver", lambda: type("D", (), {"computer": "C", "close": lambda s: closed.append(1)})())
    task = "In the form in the Google Chrome window, type the name Ada, pick Banana, light the star, then submit the form."
    agent = Agent()
    w, ask = agent._choose_window(task, "Google Chrome", NAMES.get,
                                  lambda *a, **k: FakeModel({"window": 3, "question": ""}), None, lambda *a: None)
    assert (w.number, ask, raised) == (201, None, [201])
    assert agent.window_choice["how"] == "planner" and agent.window_choice_calls() == 1
    assert agent.window_choice["chosen"] == "Planner test page"
    # Planner cannot tell, the user says which: the reply's words pick it without another call.
    models = []

    def make(*a, **k):
        models.append(FakeModel({"window": 0, "question": "Which window has the form?"}))
        return models[-1]
    agent = Agent()
    w, ask = agent._choose_window(task, "Google Chrome", NAMES.get, make, lambda q: "the planner test page",
                                  lambda *a: None)
    assert w.number == 201 and agent.window_choice["how"] == "words" and agent.window_choice_calls() == 1
    # No one to answer: the question ends the run.
    w, ask = Agent()._choose_window(task, "Google Chrome", NAMES.get, make, None, lambda *a: None)
    assert w is None and ask == "Which window has the form?"
    # One window: nothing to choose, nothing asked.
    assert closed  # the driver session for titles and raising is closed again
    monkeypatch.setattr(aw, "list_app_windows", lambda name, app_name_of, computer=None, titles=None: wins[:1])
    monkeypatch.setattr(drv, "CuaDriver", lambda: (_ for _ in ()).throw(AssertionError("no driver for one window")))
    assert Agent()._choose_window(task, "Google Chrome", NAMES.get, make, None, lambda *a: None) == (None, None)


def test_titles_from_the_driver_are_matched_by_bounds():
    ws = [Window(20, 201, 0, (80.0, 60.0, 760.0, 920.0)), Window(20, 202, 0, (140.0, 100.0, 760.0, 900.0))]
    ax = [("Distractor notes", (140.0, 100.0, 760.0, 900.0)), ("Planner test page", (80.0, 60.5, 760.0, 920.0)),
          ("Hidden", (0.0, 0.0, 10.0, 10.0))]
    assert aw.match_titles(ws, ax) == {201: "Planner test page", 202: "Distractor notes"}


DRIVER_TREE = {
    0: ('App: "Google Chrome".\nWindow 0: "Distractor notes" (current, reports input, not expanded); window=0\n'
        'Window 1: "Planner test page" (not expanded); window=1\n'),
    1: '5 standard window Distractor notes, Actions: AXRaise\n',
    2: '7 standard window Planner test page, Document: data:..., Actions: AXRaise\n'}


class DriverApp:
    def __init__(self):
        self.pressed = []

    def read(self, view="tree", window=None, menu_path=None):
        from types import SimpleNamespace
        if menu_path == ["窗口"]:
            return SimpleNamespace(text="43 菜单\n\t96 菜单项 Distractor notes\n\t97 菜单项 Planner test page")
        if menu_path:
            return SimpleNamespace(text="1 菜单")
        text = DRIVER_TREE[0] + "Application menu:\n32 menu bar\n\t36 menu bar item 窗口\n\t37 menu bar item 帮助\n" \
            if window is None else DRIVER_TREE[1 + window]
        b = {0: (140, 100, 760, 900), 1: (80, 60, 760, 920)}.get(window)
        details = lambda element: SimpleNamespace(  # noqa: E731
            text=f'"geometry.bounds": {{"x": {b[0]}, "y": {b[1]}, "width": {b[2]}, "height": {b[3]}}}')
        return SimpleNamespace(text=text, read_details=details)

    def element(self, n):
        from types import SimpleNamespace
        return SimpleNamespace(perform_action=lambda a: self.pressed.append((n, a)))


def test_titles_and_menu_raise_go_through_the_driver(monkeypatch):
    from types import SimpleNamespace
    app = DriverApp()
    computer = SimpleNamespace(list_windows=lambda app_name: {"windows": [{"app_id": 0}, {"app_id": 0}]},
                               app=lambda aid: app)
    assert aw.driver_windows(computer, "Google Chrome") == [("Distractor notes", (140, 100, 760, 900)),
                                                            ("Planner test page", (80, 60, 760, 920))]
    ws = [Window(20, 201, 0, (80.0, 60.0, 760.0, 920.0)), Window(20, 202, 0, (140.0, 100.0, 760.0, 900.0))]
    monkeypatch.setattr(aw, "window_titles", lambda pids: {201: "", 202: ""})  # no Screen Recording
    monkeypatch.setattr(aw, "on_screen_windows", lambda: ws)
    assert aw.app_titles({20}, computer, "Google Chrome") == {201: "Planner test page", 202: "Distractor notes"}
    assert aw.app_titles({20}) == {201: "", 202: ""}  # no driver: no titles, never this process's AX
    monkeypatch.setattr(aw, "window_titles", lambda pids: {201: "A", 202: "B"})
    assert aw.app_titles({20}, computer, "Google Chrome") == {201: "A", 202: "B"}
    assert aw.driver_menu_raise(computer, "Google Chrome", "Planner test page") is None
    assert app.pressed == [(97, "AXPress")]
    assert "no menu" in aw.driver_menu_raise(computer, "Google Chrome", "Distractor")


def test_windows_stacked_at_the_same_bounds_pair_in_order():
    # 23:13 live attempt: Chrome opened the distractor exactly over the form; both got its title.
    b = (80.0, 60.0, 760.0, 920.0)
    ws = [Window(20, 202, 0, b), Window(20, 201, 0, b)]
    assert aw.match_titles(ws, [("Distractor notes", b), ("Planner test page", b)]) == \
        {202: "Distractor notes", 201: "Planner test page"}


MULTI = ('App: "Google Chrome".\nWindow 0: "Planner test page" (not expanded); window=0\nTree: full\n'
         'Window 1: (current, reports input); window=1\n0 standard window Planner test page\n\t11 文本栏 Name\n'
         '\t22 button Submit\n')


def test_tree_without_a_selector_still_gives_usable_element_ids(monkeypatch):
    # 23:34 live run: with two windows the tree header names no computer.app('...') selector, so
    # every element step was refused as out_of_scope (scope '') and the planner fell back to pixels.
    from types import SimpleNamespace

    from openskydive.actions import Action
    from openskydive.executor import Executor, Rules
    from openskydive.loop.task_run import TaskRun
    from tests.loop.test_task_run import REGION, FakeDriver

    app = SimpleNamespace(read=lambda view: SimpleNamespace(text=MULTI))

    class Drv:
        def __init__(self):
            self.apps = {}

        def app_for(self, sel):
            return self.apps[sel]

        def bind(self, sel, a):
            self.apps[sel] = a
    drv = Drv()
    computer = SimpleNamespace(app=lambda ref: app)
    ex = Executor(FakeDriver(), Rules(region=REGION, time_limit_s=30, min_confidence=0)).start()
    scope = Scope(pid=42, name="Google Chrome", app_ref=1, region=REGION)
    monkeypatch.setattr(task_run, "front_window", lambda pid: None)
    tr = TaskRun(computer, ex, None, scope, None, None, lambda a, w: True, app_for=drv.app_for,
                 log=lambda *a, **k: None)
    obs = tr.observe()
    assert scope.selector == "app:1" and drv.app_for("app:1") is app
    assert obs.element_id("11") == "app:1#11"
    ex.place_check = lambda points: None
    out = tr.execute(Action("click", element=obs.element_id("22"), reason="submit"))
    assert "out_of_scope" not in out["detail"]
