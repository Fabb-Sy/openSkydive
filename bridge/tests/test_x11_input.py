"""Linux on X11, the area mode's input by kind: the pointer and left button (XQueryPointer), and keys, the wheel and
other buttons from XInput2 raw events (``x11.RawInput``), over a faked libX11 and libXi. These run on every OS; the
real X server is checked separately."""

import ctypes
import threading
import time

import pytest

from openskydive_bridge import x11
from openskydive_bridge.desk_input import KINDS, AreaInput, X11Desk

OPCODE = 131


class FakeLib:
    """libX11's calls for the pointer and an event queue of raw presses, written through byref() as Xlib does."""

    def __init__(self, pointer=(300, 200, 0), xinput=True, fail_select=False, mapping=(1, 2, 3, 4, 5, 6, 7, 8, 9)):
        self.at, self.xinput, self.fail_select, self.mapping = pointer, xinput, fail_select, mapping
        self.queue, self.closed, self.handler, self.kept = [], [], None, []
        self.lock = threading.Lock()

    def XInitThreads(self):  # noqa: N802
        return 1

    def XSetErrorHandler(self, handler):  # noqa: N802
        self.handler = handler

    def XOpenDisplay(self, name):  # noqa: N802
        return 0xD15

    def XCloseDisplay(self, display):  # noqa: N802
        self.closed.append(display)

    def XDefaultRootWindow(self, display):  # noqa: N802
        return 0x1E3

    def XQueryPointer(self, display, window, root, child, x, y, wx, wy, mask):  # noqa: N802
        if self.at is None:
            return 0  # the pointer is on another screen
        x._obj.value, y._obj.value, mask._obj.value = self.at
        return 1

    def XQueryExtension(self, display, name, opcode, event, error):  # noqa: N802
        assert name == b"XInputExtension"
        opcode._obj.value = OPCODE
        return 1 if self.xinput else 0

    def XFlush(self, display):  # noqa: N802
        return 1

    def XConnectionNumber(self, display):  # noqa: N802
        return -1  # select() on it is replaced below

    def XPending(self, display):  # noqa: N802
        with self.lock:
            return len(self.queue)

    def XNextEvent(self, display, event):  # noqa: N802
        with self.lock:
            evtype, detail, extension, axes = self.queue.pop(0)
        cookie = event._obj.cookie
        event._obj.type = x11.GENERIC_EVENT
        cookie.extension, cookie.evtype = extension, evtype
        bits = (ctypes.c_ubyte * 4)()
        for axis in axes:
            bits[axis >> 3] |= 1 << (axis & 7)
        raw = x11._RawEvent(detail=detail, valuators=x11._ValuatorState(len(bits), bits, None))
        self.kept += [raw, bits]
        cookie.data = ctypes.addressof(raw)

    def XGetPointerMapping(self, display, buttons, most):  # noqa: N802
        for i, logical in enumerate(self.mapping[:most]):
            buttons[i] = logical
        return len(self.mapping)

    def XGetEventData(self, display, cookie):  # noqa: N802
        return 1

    def XFreeEventData(self, display, cookie):  # noqa: N802
        return None

    def press(self, evtype, detail=0, extension=OPCODE, axes=()):
        with self.lock:
            self.queue.append((evtype, detail, extension, axes))


class FakeXi:
    def __init__(self, version_ok=True, server=(2, 3)):
        self.version_ok, self.server, self.selected = version_ok, server, []

    def XIQueryVersion(self, display, major, minor):  # noqa: N802
        assert (major._obj.value, minor._obj.value) == (2, 2)  # 2.1 on: raw events whoever holds a grab
        major._obj.value, minor._obj.value = min((2, 2), self.server)
        return 0 if self.version_ok else 1

    def XISelectEvents(self, display, window, mask, count):  # noqa: N802
        bits = bytes(mask._obj.mask[i] for i in range(mask._obj.mask_len))
        self.selected.append((window, mask._obj.deviceid, bits, count))
        return 0


@pytest.fixture(autouse=True)
def quick_select(monkeypatch):
    monkeypatch.setattr(x11.select, "select", lambda *a: time.sleep(0.005))


def _wait(predicate, limit=2.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.005)
    return False


@pytest.mark.parametrize("evtype,detail,axes,kind", [
    (x11.XI_RAW_KEY_PRESS, 38, (), "key"),
    (x11.XI_RAW_BUTTON_PRESS, 1, (), None),  # the left button: the loop's own kind, read by position and held state
    (x11.XI_RAW_BUTTON_PRESS, 2, (), "other_button"),
    (x11.XI_RAW_BUTTON_PRESS, 3, (), "other_button"),
    (x11.XI_RAW_BUTTON_PRESS, 4, (), "scroll"),
    (x11.XI_RAW_BUTTON_PRESS, 7, (), "scroll"),
    (x11.XI_RAW_BUTTON_PRESS, 8, (), "other_button"),
    (x11.XI_RAW_MOTION, 0, (0, 1), None),  # a pointer move: read by where the pointer is
    (x11.XI_RAW_MOTION, 0, (0,), None),
    (x11.XI_RAW_MOTION, 0, (3,), "scroll"),  # a touchpad's smooth scrolling axis
    (x11.XI_RAW_MOTION, 0, (0, 1, 2), "scroll"),
])
def test_a_raw_event_is_told_by_kind(evtype, detail, axes, kind):
    assert x11.raw_kind(evtype, detail, valuators=axes) == kind


def test_a_raw_button_is_told_by_its_logical_button():
    left_handed = bytes([3, 2, 1, 4, 5, 6, 7])
    assert x11.raw_kind(x11.XI_RAW_BUTTON_PRESS, 1, left_handed) == "other_button"  # the main button: yours
    assert x11.raw_kind(x11.XI_RAW_BUTTON_PRESS, 3, left_handed) is None  # logical left: the loop's kind
    assert x11.raw_kind(x11.XI_RAW_BUTTON_PRESS, 1, bytes([0, 2, 3])) == "other_button"  # disabled: still pressed
    assert x11.raw_kind(x11.XI_RAW_BUTTON_PRESS, 9, bytes([1, 2, 3])) == "other_button"  # beyond the map


def test_raw_input_selects_key_and_button_presses_of_every_device_on_the_root():
    lib, xi = FakeLib(), FakeXi()
    raw = x11.RawInput(lib, xi)
    try:
        assert xi.selected == [(0x1E3, x11.XI_ALL_DEVICES, bytes([0, 0xA0, 0x02, 0]), 1)]  # bits 13, 15 and 17
    finally:
        raw.close()


def test_raw_input_times_each_kind_and_ignores_the_left_button_and_other_extensions():
    lib, now = FakeLib(), [100.0]
    raw = x11.RawInput(lib, FakeXi(), clock=lambda: now[0])
    try:
        now[0] = 105.0
        assert all(raw.since(kind) == 5.0 for kind in KINDS)  # nothing yet: since the watcher began
        lib.press(x11.XI_RAW_BUTTON_PRESS, 1)
        lib.press(x11.XI_RAW_KEY_PRESS, 38, extension=OPCODE + 1)  # not XInput's
        lib.press(x11.XI_RAW_BUTTON_PRESS, 5)
        assert _wait(lambda: not lib.queue)
        now[0] = 106.0
        assert raw.since("scroll") == 1.0 and raw.since("key") == 6.0 and raw.since("other_button") == 6.0
        lib.press(x11.XI_RAW_KEY_PRESS, 38)
        assert _wait(lambda: raw.since("key") == 0.0)
        now[0] = 107.0
        lib.press(x11.XI_RAW_MOTION, axes=(0, 1))
        lib.press(x11.XI_RAW_MOTION, axes=(3,))
        assert _wait(lambda: raw.since("scroll") == 0.0)
    finally:
        raw.close()
    assert lib.closed == [0xD15]


def test_once_the_watcher_stopped_or_failed_every_kind_counts_as_just_now(monkeypatch):
    lib = FakeLib()
    raw = x11.RawInput(lib, FakeXi())
    raw.close()
    assert all(raw.since(kind) == 0.0 for kind in KINDS)

    lib = FakeLib()
    raw = x11.RawInput(lib, FakeXi())
    lib.queue.append("not an event")  # XNextEvent fails on it
    assert _wait(lambda: raw.since("key") == 0.0)
    raw.close()


@pytest.mark.parametrize("lib,xi", [(FakeLib(xinput=False), FakeXi()), (FakeLib(), FakeXi(version_ok=False)),
                                    (FakeLib(), FakeXi(server=(2, 0)))],
                         ids=["no-xinput", "no-xinput-2", "xinput-2.0"])
def test_without_xinput_2_raw_input_is_refused_and_its_connection_closed(lib, xi):
    with pytest.raises(x11.X11Error):
        x11.RawInput(lib, xi)
    assert lib.closed == [0xD15]


def test_the_x11_desk_reads_the_pointer_and_left_button_from_the_server():
    lib = FakeLib(pointer=(640, 360, x11.BUTTON1_MASK | 1))  # shift held too
    desk = X11Desk(x11.Display(lib))
    assert desk.pointer() == (640.0, 360.0) and desk.left_down() is True
    lib.at = (641, 360, 1)
    assert desk.pointer() == (641.0, 360.0) and desk.left_down() is False
    lib.at = None
    assert desk.pointer() is None and desk.left_down() is None
    assert desk.since("key") is None  # no raw input: left to the idle time, as on Windows


def test_the_area_loop_sees_your_key_through_the_x11_desk():
    class Idle:
        def readable(self):
            return True

        def started(self, grace=None):
            pass

        def acting(self):
            pass

        def acted(self):
            pass

        def user_active(self):
            return False

    lib, now = FakeLib(), [10.0]
    raw = x11.RawInput(lib, FakeXi(), clock=lambda: now[0])
    try:
        watch = AreaInput(Idle(), X11Desk(x11.Display(lib), raw), clock=lambda: now[0])
        now[0] = 11.0
        watch.started()
        now[0] = 12.0
        assert watch.why() is None
        lib.press(x11.XI_RAW_KEY_PRESS, 38)
        assert _wait(lambda: watch.why() == "a key was pressed")
        lib.at = (301, 200, 0)
        assert watch.why() == "the pointer moved"
    finally:
        raw.close()


def test_on_a_left_handed_mouse_the_main_button_is_yours():
    lib, now = FakeLib(mapping=(3, 2, 1)), [50.0]
    raw = x11.RawInput(lib, FakeXi(), clock=lambda: now[0])
    try:
        now[0] = 52.0
        lib.press(x11.XI_RAW_BUTTON_PRESS, 3)  # logical left: the loop's kind
        assert _wait(lambda: not lib.queue)
        assert raw.since("other_button") == 2.0
        lib.press(x11.XI_RAW_BUTTON_PRESS, 1)  # physical 1, logical 3
        assert _wait(lambda: raw.since("other_button") == 0.0)
    finally:
        raw.close()
