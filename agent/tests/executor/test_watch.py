"""Own-click vs user-input classification and the stop wiring (no event tap needed)."""

from openskydive.executor import Executor, Rules
from openskydive.executor.watch import ESC_KEYCODE, Classifier, InputEvent, guard

DRIVER = "/Users/x/.computer-use/runtime/abc/os_adapter/macos/.build/Jiuwen CUA.app/Contents/MacOS/computer-use-driver"


def ev(t, pid=0, path=None, key=None, x=150.0, y=250.0):
    return InputEvent(type=t, ts=1, rx=2, x=x, y=y, pid=pid, state=0, key=key, path=path)


def test_driver_events_are_own_after_path_seen():
    c = Classifier()
    assert c(ev(5, pid=42, path=DRIVER)) == "own"
    assert c(ev(1, pid=42)) == "own"  # path only comes with the first event of a pid
    assert c(ev(2, pid=42)) == "own"


def test_hardware_mouse_is_user():
    c = Classifier()
    c(ev(5, pid=42, path=DRIVER))
    for t in (1, 3, 5, 6, 22):
        assert c(ev(t, pid=0)) == "user"


def test_other_process_posting_is_user():
    c = Classifier()
    assert c(ev(5, pid=77, path="/Applications/Other.app/Contents/MacOS/other")) == "user"


def test_only_esc_key_stops():
    c = Classifier()
    assert c(ev(10, key=ESC_KEYCODE)) == "user"
    assert c(ev(10, key=0)) == "ignore"


class _NoDriver:
    def click(self, x, y):
        raise AssertionError("no clicks in this test")


def _ex():
    return Executor(_NoDriver(), Rules(region=(100, 200, 400, 300))).start()


def test_guard_stops_on_user_input():
    ex = _ex()
    w = guard(ex)
    w.on_user(ev(5, x=10, y=20))
    rep = ex.wait(1)
    assert rep.reason == "user_input" and "mouse_moved" in rep.detail and rep.trigger_ns == 2


def test_guard_stops_when_own_click_lands_outside_region():
    ex = _ex()
    w = guard(ex)
    w.on_own(ev(5, pid=42, x=10, y=20))  # own pointer motion outside: tolerated (path to target)
    assert ex.running
    w.on_own(ev(1, pid=42, x=10, y=20))
    assert ex.wait(1).reason == "pointer_outside_region"
