"""Executor.execute (the step path) with the driver faked at its StepDriver seam."""

from __future__ import annotations

import threading
import time

import pytest

from openskydive.actions import Action
from openskydive.executor import Executor, Rules, guard, local_risk, normalize_chord
from openskydive.executor.driver import DRIVER_EXECUTABLE_SUFFIX, _scroll_moves
from openskydive.executor.watch import ESC_KEYCODE, KEY_DOWN, InputEvent

REGION = (100.0, 200.0, 400.0, 300.0)
IN, IN2, OUT = (150.0, 250.0), (300.0, 400.0), (50.0, 50.0)
EL = "instance:ABC:18#11"


class FakeStepDriver:
    def __init__(self, fail: bool = False):
        self.calls: list[tuple] = []
        self.fail = fail
        self.hook = None  # called with each call tuple before it is recorded

    def _rec(self, *call):
        if self.hook is not None:
            self.hook(call)
        if self.fail:
            raise RuntimeError("busy")
        self.calls.append(call)

    def click(self, x, y): self._rec("click", x, y)
    def double_click(self, x, y): self._rec("double_click", x, y)
    def type_text(self, text): self._rec("type_text", text)
    def press_key(self, chord): self._rec("press_key", chord)
    def scroll(self, x, y, dx, dy): self._rec("scroll", x, y, dx, dy)
    def drag(self, x0, y0, x1, y1): self._rec("drag", x0, y0, x1, y1)
    def element_click(self, element, count): self._rec("element_click", element, count)
    def element_type(self, element, text): self._rec("element_type", element, text)
    def element_key(self, element, chord): self._rec("element_key", element, chord)


def make(driver=None, time_limit_s=10.0, **kw):
    ex = Executor(driver or FakeStepDriver(), Rules(region=REGION, time_limit_s=time_limit_s), **kw)
    return ex.start()


@pytest.mark.parametrize("action, call", [
    (Action("click", point=IN), ("click", *IN)),
    (Action("double_click", point=IN), ("double_click", *IN)),
    (Action("click", element=EL), ("element_click", EL, 1)),
    (Action("double_click", element=EL), ("element_click", EL, 2)),
    (Action("type", text="hello"), ("type_text", "hello")),
    (Action("type", element=EL, text="hello"), ("element_type", EL, "hello")),
    (Action("key", text="Cmd+T"), ("press_key", "super+t")),
    (Action("key", text="enter"), ("press_key", "Return")),
    (Action("key", element=EL, text="esc"), ("element_key", EL, "Escape")),
    (Action("scroll", point=IN, dy=5), ("scroll", *IN, 0.0, 5)),
    (Action("drag", point=IN, to_point=IN2), ("drag", *IN, *IN2)),
])
def test_each_kind_reaches_the_driver(action, call):
    d = FakeStepDriver()
    ex = make(d)
    r = ex.execute(action, ex.epoch)
    assert r.status == "ok" and r.ok, r
    assert d.calls == [call]
    assert r.kind == action.kind and r.ms >= 0
    assert ex.running


def test_scroll_and_drag_on_an_element_refused():
    d = FakeStepDriver()
    ex = make(d)
    for a in (Action("scroll", element=EL, dy=3), Action("drag", element=EL, to_point=IN2)):
        assert ex.execute(a, ex.epoch).message.startswith("unsupported")
    assert d.calls == [] and ex.running


def test_done_and_ask_come_back_untouched():
    d = FakeStepDriver()
    ex = make(d)
    for a in (Action("done", text="finished"), Action("ask", text="which one?")):
        r = ex.execute(a, ex.epoch)
        assert r.status == "returned" and r.action is a
    assert d.calls == []


def test_long_text_is_typed_in_chunks():
    d = FakeStepDriver()
    ex = make(d)
    text = "abcdefghijklmnopqrstu"
    assert ex.execute(Action("type", text=text), ex.epoch).ok
    assert "".join(c[1] for c in d.calls) == text
    assert all(len(c[1]) <= ex.TYPE_CHUNK for c in d.calls) and len(d.calls) == 3


def test_multiline_text_and_bad_chord_refused():
    d = FakeStepDriver()
    ex = make(d)
    assert ex.execute(Action("type", text="a\nb"), ex.epoch).message.startswith("bad_text")
    assert ex.execute(Action("key", text="hyper+x"), ex.epoch).message.startswith("bad_key")
    assert d.calls == [] and ex.running


def test_wait_waits_and_is_cut_by_stop():
    ex = make()
    r = ex.execute(Action("wait", seconds=0.05), ex.epoch)
    assert r.ok and r.ms >= 45
    threading.Timer(0.05, ex.stop).start()
    t = time.monotonic()
    r = ex.execute(Action("wait", seconds=5), ex.epoch)
    assert r.status == "stopped" and time.monotonic() - t < 1


# -- rules -----------------------------------------------------------------------------

def test_stale_epoch_and_not_running_refused():
    d = FakeStepDriver()
    ex = make(d)
    old = ex.epoch
    ex.stop()
    assert ex.execute(Action("click", point=IN), old).message == "not_running"
    ex.start()
    r = ex.execute(Action("type", text="x"), old)  # decided before the stop
    assert r.status == "refused" and r.message == "stale_epoch"
    assert d.calls == []


@pytest.mark.parametrize("action", [
    Action("click", point=OUT), Action("double_click", point=OUT), Action("scroll", point=OUT, dy=1),
    Action("drag", point=IN, to_point=OUT), Action("drag", point=OUT, to_point=IN),
])
def test_pointer_outside_region_refused_and_stops(action):
    d = FakeStepDriver()
    ex = make(d)
    r = ex.execute(action, ex.epoch)
    assert r.status == "refused" and r.message.startswith("region_violation")
    assert d.calls == [] and not ex.running and ex.report.reason == "region_violation"


def test_unresolved_refused():
    ex = make()
    assert ex.execute(Action("click", target="the blue button"), ex.epoch).message.startswith("unresolved")


def test_time_limit():
    d = FakeStepDriver()
    ex = make(d, time_limit_s=0.05)
    time.sleep(0.1)
    # The fast-path worker may already have ended the run at the deadline.
    assert ex.execute(Action("key", text="a"), ex.epoch).message in ("time_limit", "not_running")
    assert ex.report.reason == "time_limit" and d.calls == []


def test_window_check_gets_the_points_and_stops_on_failure():
    seen = []
    d = FakeStepDriver()
    ex = make(d, place_check=lambda pts: seen.append(pts))
    ex.execute(Action("drag", point=IN, to_point=IN2), ex.epoch)
    ex.execute(Action("type", text="x"), ex.epoch)
    assert seen == [[IN, IN2], None] and len(d.calls) == 2
    ex2 = make(FakeStepDriver(), place_check=lambda pts: "topmost window at (150, 250) is Slack")
    r = ex2.execute(Action("click", point=IN), ex2.epoch)
    assert r.message.startswith("window_guard") and ex2.report.reason == "window_guard"


def test_driver_error_fails_and_stops():
    ex = make(FakeStepDriver(fail=True))
    r = ex.execute(Action("click", point=IN), ex.epoch)
    assert r.status == "failed" and ex.report.reason == "driver_error"


def test_fast_path_and_step_path_never_overlap_on_the_driver():
    from openskydive.executor.scripted import proposal_at

    busy = threading.Lock()
    overlaps = []

    class Slow(FakeStepDriver):
        def _rec(self, *call):
            if not busy.acquire(blocking=False):
                overlaps.append(call)
                return
            time.sleep(0.01)
            busy.release()

    ex = make(Slow())
    for i in range(20):
        ex.propose(proposal_at(*IN, REGION, ex.epoch, i))
        ex.execute(Action("click", point=IN2), ex.epoch)
    assert overlaps == []


# -- risk gate -----------------------------------------------------------------------------

def test_risky_needs_a_yes():
    d = FakeStepDriver()
    ex = make(d)
    a = Action("click", point=IN, risky=True, reason="send the email")
    assert ex.execute(a, ex.epoch).message.startswith("risky_unconfirmed")
    asked = []
    r = ex.execute(a, ex.epoch, confirm=lambda act, why: asked.append(why) or False)
    assert r.message.startswith("declined") and asked == ["planner marked risky"]
    assert d.calls == []
    assert ex.execute(a, ex.epoch, confirm=lambda act, why: True).ok
    assert d.calls == [("click", *IN)]


def test_local_backstop_overrides_planner_flag():
    d = FakeStepDriver()
    ex = make(d)
    a = Action("key", text="cmd+q", risky=False)
    r = ex.execute(a, ex.epoch)
    assert r.message == "risky_unconfirmed: key super+q quits the app"
    assert ex.execute(a, ex.epoch, confirm=lambda act, why: True).ok
    assert d.calls == [("press_key", "super+q")]


def test_stop_while_user_decides_refuses():
    d = FakeStepDriver()
    ex = make(d)
    r = ex.execute(Action("click", point=IN, risky=True), ex.epoch,
                   confirm=lambda act, why: ex.stop("user_input") is not None)
    assert r.message == "not_running" and d.calls == []


@pytest.mark.parametrize("chord", ["cmd+q", "Command+W", "cmd+option+w", "cmd+enter", "cmd+backspace",
                                   "cmd+delete", "shift+cmd+backspace", "cmd+shift+q", "ctrl+cmd+q",
                                   "cmd+alt+esc"])
def test_local_risky_chords(chord):
    assert local_risk(Action("key", text=chord)) is not None


@pytest.mark.parametrize("action", [Action("key", text=c) for c in ("cmd+t", "Return", "backspace", "cmd+c", "esc")]
                         + [Action("type", text="delete everything"), Action("click", point=IN)])
def test_not_locally_risky(action):
    assert local_risk(action) is None


def test_normalize_chord():
    assert normalize_chord("Shift+Cmd+T") == "super+shift+t"
    assert normalize_chord("ctrl+alt+PageDown") == "ctrl+alt+Page_Down"
    assert normalize_chord("F5") == "F5"
    with pytest.raises(ValueError):
        normalize_chord("cmd+")


def test_scroll_lines_to_pages():
    assert _scroll_moves(0, 5) == [("down", 0.5)]
    assert _scroll_moves(-20, -10) == [("up", 1.0), ("left", 2.0)]


# -- input tap across driver-generated trains ---------------------------------------------------

DRIVER_PID = 4242
HW = 0


def ev(t, x=150.0, y=250.0, pid=DRIVER_PID, key=None, first=False):
    return InputEvent(t, 0, 0, x, y, pid, 0, key, ("/x" + DRIVER_EXECUTABLE_SUFFIX) if first else None)


def test_driver_typing_is_own_but_user_esc_stops_mid_type():
    """Typing is a train of driver key events (Esc among them when the planner presses it):
    none may stop the run; the user's hardware Esc must, and typing stops at the next chunk."""
    d = FakeStepDriver()
    ex = make(d)
    w = guard(ex)
    n = [0]
    classes = []

    def feed(e):
        c = w.classify(e)
        classes.append(c)
        if c == "user":
            w.on_user(e)
        elif c == "own":
            w.on_own(e)

    def hook(call):
        n[0] += 1
        for i, ch in enumerate(call[1]):
            feed(ev(KEY_DOWN, key=ESC_KEYCODE if ch == "~" else 0, first=(n[0] == 1 and i == 0)))
        if n[0] == 2:
            feed(ev(KEY_DOWN, pid=HW, key=ESC_KEYCODE))  # the user presses Esc

    d.hook = hook
    r = ex.execute(Action("type", text="ab~cdefg" + "h" * 40), ex.epoch)  # "~" = a driver-posted Esc
    assert classes.count("user") == 1 and classes[:8].count("own") == 8
    assert r.status == "stopped" and len(d.calls) == 2
    assert ex.report.reason == "user_input" and f"key={ESC_KEYCODE}" in ex.report.detail
    # The planner's own Esc chord is the driver's event too: it does not stop the run.
    ex.start()
    d.hook = lambda call: feed(ev(KEY_DOWN, key=ESC_KEYCODE))
    assert ex.execute(Action("key", text="esc"), ex.epoch).ok and ex.running


def test_drag_and_scroll_trains_are_own_until_the_user_moves():
    d = FakeStepDriver()
    ex = make(d)
    w = guard(ex)

    def feed(e):
        c = w.classify(e)
        (w.on_user if c == "user" else w.on_own)(e)
        return c

    def drag_train(call):
        x0, y0, x1, y1 = call[1:]
        out = [feed(ev(1, x0, y0, first=True))]
        for i in range(1, 20):
            out.append(feed(ev(6, x0 + (x1 - x0) * i / 20, y0 + (y1 - y0) * i / 20)))
        out.append(feed(ev(2, x1, y1)))
        assert set(out) == {"own"}

    d.hook = drag_train
    assert ex.execute(Action("drag", point=IN, to_point=IN2), ex.epoch).ok and ex.running

    d.hook = lambda call: [feed(ev(22, call[1], call[2])) for _ in range(30)]
    assert ex.execute(Action("scroll", point=IN, dy=10), ex.epoch).ok and ex.running

    def drag_with_user(call):
        drag_train(call)
        feed(ev(5, 400, 300, pid=HW))  # the user moves the mouse during the train

    d.hook = drag_with_user
    r = ex.execute(Action("drag", point=IN, to_point=IN2), ex.epoch)
    assert r.status == "stopped" and ex.report.reason == "user_input"
