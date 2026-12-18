"""The X11 display, read through libX11 (ctypes): window properties (the app in front), the pointer, and your
keys, wheel and buttons by kind (``RawInput``, the XInput2 extension), on Linux.

Linux only, and X11 sessions only. A Wayland session is refused (``session_problem``), even when it runs XWayland
and so has a ``DISPLAY``: there an X client sees only the other X clients' windows, never which app is in front.

Xlib's default error handler ends the process on any protocol error (a window that closed between two calls is
enough), so opening a ``Display`` puts in a handler that only counts errors, and every call here is checked against
that count. A lost connection (the X server ended: the desktop session is over) ends the process, as Xlib does by
default; where libX11 exports ``XSetIOExitHandler`` (not Ubuntu 24.04's 1.8.7) the connection is only marked lost
and every later read raises. Either way nothing more is clicked.
Calls hold one lock: the loop reads from a thread.

Nothing here needs a permission or leaves the computer: it asks the local X server about its own windows.
"""

import ctypes
import ctypes.util
import logging
import os
import select
import threading
import time
from typing import Callable, Mapping

log = logging.getLogger(__name__)

SUCCESS = 0
GRAB_SUCCESS, ALREADY_GRABBED, GRAB_FROZEN = 0, 1, 4  # XGrabPointer's answers (2, 3: invalid time, not viewable)
GRAB_MODE_ASYNC = 1
CURRENT_TIME = 0
ANY_PROPERTY_TYPE = 0
_LONG_READ = 1024  # 32-bit items read from a property at most (a window id, a pid, a short list)

_lock = threading.RLock()
_errors = [0]  # protocol errors seen by the handler, process-wide (one handler per process)
_lost: set[int] = set()  # connections the X server dropped
_HANDLER_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_IO_HANDLER_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)
_IO_EXIT_TYPE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)


@_HANDLER_TYPE
def _count_error(_display, _event):
    _errors[0] += 1
    return 0


@_IO_HANDLER_TYPE
def _lost_connection(display):  # instead of printing and exiting: the reads on it raise from now on
    _lost.add(display)
    return 0


@_IO_EXIT_TYPE
def _stay(display, _data):  # instead of exit(): Xlib returns to the call, which then sees the connection lost
    _lost.add(display)


class X11Error(OSError):
    """The X server refused a request (a window that is gone), or there is no X display."""


def session_problem(env: Mapping[str, str] | None = None) -> str | None:
    """Why this is not an X11 session (Wayland, or no display), or None when it is."""
    env = os.environ if env is None else env
    if env.get("WAYLAND_DISPLAY") or env.get("XDG_SESSION_TYPE", "").casefold() == "wayland":
        return "a Wayland session: which app is in front cannot be read there"
    if not env.get("DISPLAY"):
        return "no X11 display (DISPLAY is not set)"
    return None


def load() -> ctypes.CDLL:
    """libX11, with the calls used here typed."""
    name = ctypes.util.find_library("X11") or "libX11.so.6"
    lib = ctypes.CDLL(name)
    lib.XInitThreads.restype = ctypes.c_int
    lib.XInitThreads.argtypes = []
    lib.XOpenDisplay.restype = ctypes.c_void_p
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    lib.XCloseDisplay.restype = ctypes.c_int
    lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    lib.XDefaultRootWindow.restype = ctypes.c_ulong
    lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    lib.XInternAtom.restype = ctypes.c_ulong
    lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.XGetWindowProperty.restype = ctypes.c_int
    lib.XGetWindowProperty.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
    lib.XFree.restype = ctypes.c_int
    lib.XFree.argtypes = [ctypes.c_void_p]
    lib.XSetErrorHandler.restype = ctypes.c_void_p
    lib.XSetErrorHandler.argtypes = [_HANDLER_TYPE]
    lib.XSetIOErrorHandler.restype = ctypes.c_void_p
    lib.XSetIOErrorHandler.argtypes = [_IO_HANDLER_TYPE]
    try:
        lib.XSetIOExitHandler.restype = None
        lib.XSetIOExitHandler.argtypes = [ctypes.c_void_p, _IO_EXIT_TYPE, ctypes.c_void_p]
    except AttributeError:  # libX11 before 1.7: a lost connection still ends the process
        pass
    lib.XQueryPointer.restype = ctypes.c_int
    lib.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.POINTER(ctypes.c_ulong)] * 2 + [
        ctypes.POINTER(ctypes.c_int)] * 4 + [ctypes.POINTER(ctypes.c_uint)]
    lib.XQueryExtension.restype = ctypes.c_int
    lib.XQueryExtension.argtypes = [ctypes.c_void_p, ctypes.c_char_p] + [ctypes.POINTER(ctypes.c_int)] * 3
    lib.XConnectionNumber.restype = ctypes.c_int
    lib.XConnectionNumber.argtypes = [ctypes.c_void_p]
    lib.XPending.restype = ctypes.c_int
    lib.XPending.argtypes = [ctypes.c_void_p]
    lib.XNextEvent.restype = ctypes.c_int
    lib.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.XGetEventData.restype = ctypes.c_int
    lib.XGetEventData.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.XFreeEventData.restype = None
    lib.XFreeEventData.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.XFlush.restype = ctypes.c_int
    lib.XFlush.argtypes = [ctypes.c_void_p]
    lib.XGetPointerMapping.restype = ctypes.c_int
    lib.XGetPointerMapping.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_int]
    lib.XGrabPointer.restype = ctypes.c_int
    lib.XGrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    lib.XUngrabPointer.restype = ctypes.c_int
    lib.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    lib.XSync.restype = ctypes.c_int
    lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    return lib


def load_xi() -> ctypes.CDLL:
    """libXi (the XInput2 extension), with the calls used here typed."""
    lib = ctypes.CDLL(ctypes.util.find_library("Xi") or "libXi.so.6")
    lib.XIQueryVersion.restype = ctypes.c_int
    lib.XIQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
    lib.XISelectEvents.restype = ctypes.c_int
    lib.XISelectEvents.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XIEventMask), ctypes.c_int]
    return lib


def connect(lib, name: str | None = None) -> int:
    """A new connection to the X server, with the handlers above; raises when there is none."""
    with _lock:
        lib.XInitThreads()
        lib.XSetErrorHandler(_count_error)
        display = lib.XOpenDisplay(name.encode() if name else None)
        if not display:
            raise X11Error("the X display could not be opened")
        _lost.discard(display)  # a new connection at the address of one lost before
        # A lost connection means the X server ended: the desktop session is over, so nothing can be clicked any
        # more. Without XSetIOExitHandler, Xlib's own handler ends the process: the bridge stops, and with it any
        # loop; it fails stopped, never on. With it, the reads raise and the loop stops on that. (Python cannot keep
        # Xlib from exiting otherwise: a ctypes callback cannot leave the Xlib call without returning to it.)
        exit_handler = getattr(lib, "XSetIOExitHandler", None)
        if exit_handler is not None:
            lib.XSetIOErrorHandler(_lost_connection)
            exit_handler(display, _stay, None)
        else:
            log.debug("libX11 has no XSetIOExitHandler: losing the X server ends the bridge")
    return display


def lost(display) -> bool:
    return display in _lost


class Display:
    """One connection to the X server, for reading window properties."""

    def __init__(self, lib=None, name: str | None = None):
        self._lib = lib if lib is not None else load()
        self._display = connect(self._lib, name)
        self.root = int(self._lib.XDefaultRootWindow(self._display))
        self._atoms: dict[str, int] = {}

    def atom(self, name: str) -> int:
        """The atom's number, 0 when the server has none of that name (no window can have such a property)."""
        if name not in self._atoms:
            with _lock:
                if lost(self._display):
                    raise X11Error("the connection to the X server was lost")
                found = int(self._lib.XInternAtom(self._display, name.encode(), 1))  # only if it exists
                if lost(self._display):
                    raise X11Error("the connection to the X server was lost")
                self._atoms[name] = found
        return self._atoms[name]

    def _property(self, window: int, name: str) -> tuple[int, int, bytes] | None:
        """(format, item count, raw bytes) of a property, or None when the window has none."""
        atom = self.atom(name)
        if not atom:
            return None
        kind, fmt, count, after = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.c_void_p()
        with _lock:
            before = _errors[0]
            status = self._lib.XGetWindowProperty(
                self._display, window, atom, 0, _LONG_READ, 0, ANY_PROPERTY_TYPE, ctypes.byref(kind),
                ctypes.byref(fmt), ctypes.byref(count), ctypes.byref(after), ctypes.byref(data))
            failed = _errors[0] != before or lost(self._display)
            try:
                if failed or status != SUCCESS:
                    raise X11Error(f"the X server refused to read {name}")
                if not kind.value or not data.value:
                    return None
                # format 32 comes as C longs (8 bytes on 64-bit), 16 as shorts, 8 as bytes
                size = {32: ctypes.sizeof(ctypes.c_long), 16: 2, 8: 1}.get(fmt.value)
                if size is None:
                    return None
                return fmt.value, count.value, ctypes.string_at(data.value, size * count.value)
            finally:
                if data.value:
                    self._lib.XFree(data)

    def cardinals(self, window: int, name: str) -> list[int] | None:
        """A 32-bit property (CARDINAL, WINDOW, ATOM) as numbers, or None when the window has none."""
        found = self._property(window, name)
        if found is None or found[0] != 32:
            return None
        _, count, raw = found
        return list((ctypes.c_ulong * count).from_buffer_copy(raw))

    def text(self, window: int, name: str) -> str | None:
        """An 8-bit property (STRING, UTF8_STRING) as text, or None when the window has none."""
        found = self._property(window, name)
        if found is None or found[0] != 8:
            return None
        return found[2].split(b"\0", 1)[0].decode("utf-8", "replace")

    def pointer(self) -> tuple[int, int, int] | None:
        """The pointer on the root window (x, y in pixels) and the buttons and modifiers held (X's mask), or None
        when it is on another screen or cannot be read."""
        root, child = ctypes.c_ulong(), ctypes.c_ulong()
        x, y, wx, wy, mask = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint()
        with _lock:
            if not self._display or lost(self._display):
                return None
            before = _errors[0]
            same_screen = self._lib.XQueryPointer(
                self._display, self.root, ctypes.byref(root), ctypes.byref(child), ctypes.byref(x), ctypes.byref(y),
                ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask))
            if _errors[0] != before or not same_screen or lost(self._display):
                return None
        return x.value, y.value, mask.value

    def pointer_taken(self) -> bool | None:
        """Whether another client holds the pointer (an active grab: the shell's menu, overview or switcher, a
        drag, a held button): asks for it on the root, and lets it go at once. None when it cannot be told."""
        with _lock:
            if not self._display or lost(self._display):
                return None
            before = _errors[0]
            status = None
            try:
                status = self._lib.XGrabPointer(self._display, self.root, 0, 0, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, 0,
                                                0, CURRENT_TIME)
            finally:  # let go whatever happens: a pointer kept would take your clicks
                if status in (GRAB_SUCCESS, None):  # None: the call did not come back; let go to be sure
                    self._lib.XUngrabPointer(self._display, CURRENT_TIME)
                self._lib.XSync(self._display, 0)
            if _errors[0] != before or lost(self._display):
                return None
        if status in (ALREADY_GRABBED, GRAB_FROZEN):
            return True
        return False if status == GRAB_SUCCESS else None

    def close(self) -> None:
        with _lock:
            if self._display:
                if not lost(self._display):  # Xlib cannot close a lost connection cleanly: left as it is
                    self._lib.XCloseDisplay(self._display)
                self._display = None


def open_display(lib=None) -> Display | None:
    """The X display, or None (with the reason logged) where there is none to read."""
    problem = session_problem()
    if problem is not None:
        log.info("Cannot read X11 here: %s", problem)
        return None
    try:
        return Display(lib)
    except (OSError, AttributeError) as error:
        log.info("Cannot read X11 here: %s", type(error).__name__)
        return None


# --- Your keys, wheel and buttons, by kind: XInput2 raw events -------------------------------------------------------

BUTTON1_MASK = 1 << 8  # the left button held, in XQueryPointer's mask
GENERIC_EVENT = 35  # XGenericEvent: how XInput2 events come
XI_ALL_DEVICES = 0
XI_RAW_KEY_PRESS, XI_RAW_BUTTON_PRESS, XI_RAW_MOTION = 13, 15, 17
_POLL = 0.1  # s the watcher waits on the connection before it looks whether it was stopped


class XIEventMask(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("mask_len", ctypes.c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte))]


class _Cookie(ctypes.Structure):  # XGenericEventCookie
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
                ("cookie", ctypes.c_uint), ("data", ctypes.c_void_p)]


class _Event(ctypes.Union):  # XEvent: 24 longs, of which only the generic event's cookie is read here
    _fields_ = [("type", ctypes.c_int), ("cookie", _Cookie), ("pad", ctypes.c_long * 24)]


class _ValuatorState(ctypes.Structure):  # XIValuatorState
    _fields_ = [("mask_len", ctypes.c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte)),
                ("values", ctypes.POINTER(ctypes.c_double))]


class _RawEvent(ctypes.Structure):  # XIRawEvent
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
                ("time", ctypes.c_ulong), ("deviceid", ctypes.c_int), ("sourceid", ctypes.c_int),
                ("detail", ctypes.c_int), ("flags", ctypes.c_int), ("valuators", _ValuatorState),
                ("raw_values", ctypes.POINTER(ctypes.c_double))]


def raw_kind(evtype: int, detail: int, mapping: bytes = b"", valuators: tuple[int, ...] = ()) -> str | None:
    """What a raw XInput2 event is (``desk_input.KINDS``), or None: the left button (the loop's own kind, read by
    position and held state) and a plain pointer move (read by where the pointer is).

    A raw button is the device's physical button; ``mapping`` (``XGetPointerMapping``) turns it into the logical
    one the left button of ``XQueryPointer`` is, so a left-handed mouse's main button is the loop's kind and its
    other one is yours. A motion that moves any axis beyond x and y (0, 1) is a touchpad's or wheel's smooth
    scrolling (or a pen's pressure): yours, as scrolling."""
    if evtype == XI_RAW_KEY_PRESS:
        return "key"
    if evtype == XI_RAW_BUTTON_PRESS:
        logical = mapping[detail - 1] if 1 <= detail <= len(mapping) else detail
        if logical == 1:
            return None
        return "scroll" if 4 <= logical <= 7 else "other_button"  # 0, a disabled button: still pressed by you
    if evtype == XI_RAW_MOTION:
        return "scroll" if any(axis >= 2 for axis in valuators) else None
    return None


def _axes(state: _ValuatorState) -> tuple[int, ...]:
    """The axes a raw event moved (the bits set in its valuator mask)."""
    return tuple(byte * 8 + bit for byte in range(max(0, state.mask_len)) for bit in range(8)
                 if state.mask[byte] & (1 << bit))


class RawInput:
    """Watches every key press and mouse button press on the X server (XInput2 raw events, from any device and
    any client, including other programs' synthetic input) on its own connection and thread, and keeps when each
    kind last came.

    Raw events reach this client whichever window has the focus and whichever client holds a grab (XInput 2.1 and
    later; asked for at 2.2), from every device (``XIAllDevices``), and need no permission. Smooth scrolling comes
    as raw motion of a scroll axis (``raw_kind``). A press is timed when the thread takes it from the connection: later than it happened, so
    it counts as more recent, never less. Once the watcher has stopped or failed, ``since`` says 0 for every kind:
    it can no longer vouch that nothing came, so the area loop stops.
    """

    def __init__(self, lib=None, xi=None, name: str | None = None, clock: Callable[[], float] = time.monotonic):
        self._lib = lib if lib is not None else load()
        self._xi = xi if xi is not None else load_xi()
        self._clock = clock
        self._display = connect(self._lib, name)
        try:
            self._select()
        except Exception:
            with _lock:
                self._lib.XCloseDisplay(self._display)
            raise
        self._started = clock()
        self._last: dict[str, float] = {}
        self._failed = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="x11-raw-input", daemon=True)
        self._thread.start()

    def _select(self) -> None:
        opcode, event, error = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        with _lock:
            if not self._lib.XQueryExtension(self._display, b"XInputExtension", ctypes.byref(opcode),
                                             ctypes.byref(event), ctypes.byref(error)):
                raise X11Error("the X server has no XInput extension")
            major, minor = ctypes.c_int(2), ctypes.c_int(2)
            if (self._xi.XIQueryVersion(self._display, ctypes.byref(major), ctypes.byref(minor)) != SUCCESS
                    or (major.value, minor.value) < (2, 1)):
                raise X11Error("the X server has no XInput 2.1 (raw events during another client's grab)")
            bits = (ctypes.c_ubyte * 4)()
            for kind in (XI_RAW_KEY_PRESS, XI_RAW_BUTTON_PRESS, XI_RAW_MOTION):
                bits[kind >> 3] |= 1 << (kind & 7)
            mask = XIEventMask(XI_ALL_DEVICES, len(bits), bits)
            before = _errors[0]
            root = self._lib.XDefaultRootWindow(self._display)
            self._xi.XISelectEvents(self._display, root, ctypes.byref(mask), 1)
            self._lib.XFlush(self._display)
            if _errors[0] != before:
                raise X11Error("the X server refused the raw input events")
        self._opcode = opcode.value

    def _run(self) -> None:
        try:
            fd = self._lib.XConnectionNumber(self._display)
            event = _Event()
            while not self._stop.is_set():
                select.select([fd], [], [], _POLL)
                with _lock:
                    if lost(self._display):
                        raise X11Error("the connection to the X server was lost")
                    while self._lib.XPending(self._display):
                        self._lib.XNextEvent(self._display, ctypes.byref(event))
                        self._take(event)
        except Exception as error:  # noqa: BLE001 - any failure: it can no longer vouch
            log.info("Stopped reading your keys and buttons by kind: %s", type(error).__name__)
            self._failed = True
        finally:
            with _lock:
                if self._display:
                    if not lost(self._display):
                        self._lib.XCloseDisplay(self._display)
                    self._display = None

    def _take(self, event: _Event) -> None:
        cookie = event.cookie
        if event.type != GENERIC_EVENT or cookie.extension != self._opcode:
            return
        if not self._lib.XGetEventData(self._display, ctypes.byref(cookie)):
            return
        try:
            raw = ctypes.cast(cookie.data, ctypes.POINTER(_RawEvent)).contents
            mapping, axes = b"", ()
            if cookie.evtype == XI_RAW_BUTTON_PRESS:
                buttons = (ctypes.c_ubyte * 256)()
                mapping = bytes(buttons[:self._lib.XGetPointerMapping(self._display, buttons, 256)])
            elif cookie.evtype == XI_RAW_MOTION:
                axes = _axes(raw.valuators)
            kind = raw_kind(cookie.evtype, raw.detail, mapping, axes)
            if kind is not None:
                self._last[kind] = self._clock()
        finally:
            self._lib.XFreeEventData(self._display, ctypes.byref(cookie))

    def since(self, kind: str) -> float:
        """Seconds since the last press of this kind; since the watcher began when none came; 0 once it stopped."""
        if self._failed or self._stop.is_set() or not self._thread.is_alive():
            return 0.0
        return max(0.0, self._clock() - self._last.get(kind, self._started))

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2 * _POLL + 1)
