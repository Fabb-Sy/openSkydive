"""Tells your mouse and keyboard apart from the area mode's own clicks, by kind of input, not by time alone.

The desktop's idle time says only when the last input came, from anyone: one of your inputs followed
closely by one of the loop's clicks is hidden by it, and a grace around the loop's clicks covers much of
the time between them. So while the area mode clicks (``AreaInput``):

1. **The pointer, by where it is.** After each click returns, the pointer's position is read; at any later
   check, a pointer more than ``POINTER_TOLERANCE`` px from there is yours. The loop starts from where the
   pointer is once the overlay has stepped aside, after your answer.
2. **Keys, the scroll wheel, the right and other mouse buttons, by their own idle time.** The loop sends
   none of these, so any one of them since the loop began is yours, with no grace.
3. **The left button held down.** The loop's clicks press and let go at once, so the left button down at a
   check (never inside the loop's own click) is yours.
4. **The desktop's idle time** (``hands_off``), as before, the third line.

What this cannot see: a short left click of yours where the pointer already is, with no movement, followed
at once by the loop's own click; and a movement that starts and ends inside one of the loop's clicks.

The desk is read through ``DeskInput``: macOS (CoreGraphics, the HID system state), Windows (the pointer
and the left button only: Windows gives no idle time by kind of input, so keys, the wheel and the other
buttons are left to the third line), Linux on X11 (the pointer and the left button from XQueryPointer; keys,
the wheel and the other buttons from XInput2's raw events, or left to the third line where the X server has
no XInput2), and nothing elsewhere (a Wayland session included).
"""

import ctypes
import ctypes.util
import logging
import sys
import time
from typing import Callable, Protocol

log = logging.getLogger(__name__)

# px the pointer may be from where the last click left it and still be the loop's: to be set from the
# desktop measurement (where the driver leaves the pointer after a click: at the point, back where it was,
# or a pixel or two off). Until then the strictest: anywhere else is you.
POINTER_TOLERANCE = 0.0
KINDS = ("key", "scroll", "other_button")  # input the loop never sends, read by its own idle time
SAID = {"key": "a key was pressed", "scroll": "the scroll wheel turned",
        "other_button": "the right or another mouse button was pressed"}


class DeskInput(Protocol):
    def pointer(self) -> tuple[float, float] | None:
        """Where the pointer is, in screen points; None when it cannot be read."""

    def since(self, kind: str) -> float | None:
        """Seconds since the last input of this kind (``KINDS``), from anyone; None where it cannot be read."""

    def left_down(self) -> bool | None:
        """Whether the left mouse button is down now; None where it cannot be read."""


class AreaInput:
    """The area loop's input check (watch_click's ``InputWatch``), with ``why`` saying what of yours it saw."""

    def __init__(self, idle, desk: DeskInput, clock: Callable[[], float] = time.monotonic,
                 tolerance: float = POINTER_TOLERANCE):
        self._idle = idle  # the third line: watch_click's ``LoopInput`` on the desktop's idle time
        self._desk = desk
        self._clock = clock
        self._tolerance = tolerance
        self._since = clock()
        self._at = desk.pointer()
        self._acting = False

    def readable(self) -> bool:
        return self._idle.readable() and self._desk.pointer() is not None

    def started(self, grace: float | None = None) -> None:
        """The loop begins: input from now on is yours, and the pointer belongs where it is."""
        self._idle.started(grace=grace)
        self._since = self._clock()
        self._at = self._desk.pointer()
        self._acting = False

    def acting(self) -> None:
        self._idle.acting()
        self._acting = True

    def acted(self) -> None:
        """The click returned: where the pointer is now is where the loop left it."""
        self._idle.acted()
        self._acting = False
        self._at = self._desk.pointer()

    def user_active(self) -> bool:
        return self.why() is not None

    def why(self) -> str | None:
        """What of yours was seen since the loop began, or None."""
        at = self._desk.pointer()
        if at is None or self._at is None:
            return "the pointer could not be read"
        if max(abs(at[0] - self._at[0]), abs(at[1] - self._at[1])) > self._tolerance:
            return "the pointer moved"
        elapsed = self._clock() - self._since
        for kind in KINDS:
            idle = self._desk.since(kind)
            if idle is not None and idle < elapsed:
                return SAID[kind]
        if not self._acting and self._desk.left_down():
            return "the left mouse button is held down"
        if self._idle.user_active():
            return "the mouse or keyboard was used"
        return None


# --- macOS: CoreGraphics ------------------------------------------------------------------------------------------

HID_SYSTEM_STATE = 1  # kCGEventSourceStateHIDSystemState: the hardware's input, whoever posted it
LEFT_BUTTON = 0  # kCGMouseButtonLeft
MAC_EVENT_TYPES = {
    "key": (10, 11, 12),  # kCGEventKeyDown, kCGEventKeyUp, kCGEventFlagsChanged
    "scroll": (22,),  # kCGEventScrollWheel
    "other_button": (3, 4, 7, 25, 26, 27),  # right down, up, dragged; other down, up, dragged
}


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class MacDesk:
    def __init__(self, graphics, foundation):
        graphics.CGEventCreate.restype = ctypes.c_void_p
        graphics.CGEventCreate.argtypes = [ctypes.c_void_p]
        graphics.CGEventGetLocation.restype = _Point
        graphics.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        graphics.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
        graphics.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
        graphics.CGEventSourceButtonState.restype = ctypes.c_bool
        graphics.CGEventSourceButtonState.argtypes = [ctypes.c_int32, ctypes.c_uint32]
        foundation.CFRelease.restype = None
        foundation.CFRelease.argtypes = [ctypes.c_void_p]
        self._cg = graphics
        self._cf = foundation

    def pointer(self) -> tuple[float, float] | None:
        event = self._cg.CGEventCreate(None)
        if not event:
            return None
        try:
            point = self._cg.CGEventGetLocation(event)
            return point.x, point.y
        finally:
            self._cf.CFRelease(event)

    def since(self, kind: str) -> float | None:
        return min(self._cg.CGEventSourceSecondsSinceLastEventType(HID_SYSTEM_STATE, event)
                   for event in MAC_EVENT_TYPES[kind])

    def left_down(self) -> bool | None:
        return bool(self._cg.CGEventSourceButtonState(HID_SYSTEM_STATE, LEFT_BUTTON))


def _mac() -> DeskInput | None:
    graphics = (ctypes.util.find_library("CoreGraphics")
                or "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    foundation = (ctypes.util.find_library("CoreFoundation")
                  or "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    desk = MacDesk(ctypes.CDLL(graphics), ctypes.CDLL(foundation))
    return desk if desk.pointer() is not None else None


# --- Windows: user32 ----------------------------------------------------------------------------------------------

VK_LBUTTON = 0x01


class _WinPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class WindowsDesk:
    """The pointer (GetCursorPos) and the left button (GetAsyncKeyState, the physical button). Windows has no
    idle time by kind of input (GetLastInputInfo is of any input), so ``since`` cannot be read here."""

    def __init__(self, user32):
        self._user32 = user32

    def pointer(self) -> tuple[float, float] | None:
        point = _WinPoint()
        if not self._user32.GetCursorPos(ctypes.byref(point)):
            return None
        return float(point.x), float(point.y)

    def since(self, kind: str) -> float | None:
        return None

    def left_down(self) -> bool | None:
        return bool(self._user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)


def _windows() -> DeskInput | None:
    desk = WindowsDesk(ctypes.WinDLL("user32"))  # type: ignore[attr-defined]
    return desk if desk.pointer() is not None else None


# --- Linux on X11: XQueryPointer and XInput2 ---------------------------------------------------------------------


class X11Desk:
    """The pointer and the left button (XQueryPointer, the X server's own state, whoever moved it), and keys, the
    wheel and the other buttons by kind (``x11.RawInput``; None without it, left to the third line as on
    Windows). Pixels on the root window: the X server's points, as the driver's clicks are."""

    def __init__(self, display, raw=None):
        self._x = display
        self._raw = raw

    def pointer(self) -> tuple[float, float] | None:
        found = self._x.pointer()
        return None if found is None else (float(found[0]), float(found[1]))

    def since(self, kind: str) -> float | None:
        return None if self._raw is None else self._raw.since(kind)

    def left_down(self) -> bool | None:
        from .x11 import BUTTON1_MASK

        found = self._x.pointer()
        return None if found is None else bool(found[2] & BUTTON1_MASK)


def _linux() -> DeskInput | None:
    from . import x11

    display = x11.open_display()
    if display is None:
        return None
    try:
        raw = x11.RawInput()
    except (OSError, AttributeError) as error:
        log.info("Cannot read your keys, wheel and other buttons by kind here (%s): left to the idle time",
                 type(error).__name__)
        raw = None
    desk = X11Desk(display, raw)
    if desk.pointer() is None:
        if raw is not None:
            raw.close()
        display.close()
        return None
    return desk


def desk_input(system: str | None = None) -> DeskInput | None:
    """This desktop's input by kind, or None where it cannot be read (and the area mode is then not offered)."""
    system = system or sys.platform
    if system.startswith("linux"):
        system = "linux"
    reader = {"darwin": _mac, "win32": _windows, "linux": _linux}.get(system)
    if reader is None:
        return None
    try:
        return reader()
    except (OSError, AttributeError, ValueError) as error:
        log.info("Cannot read the pointer and input by kind here: %s", type(error).__name__)
        return None
