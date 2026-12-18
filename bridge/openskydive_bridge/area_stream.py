"""A frame source for the area mode (``frame_source``) on macOS: the agreed window's place on screen as it shows.

One driver read per click costs about 300 ms, which leaves no room in ``watch_area.MAX_AGE`` for the model and the
click. A stream of the window's place on screen (``screen_stream``, ScreenCaptureKit) has a new frame within a few
ms of every change. This module finds the window the driver read (its app, title and size: exactly one, never a
guess), starts the stream at the driver picture's scale, so a frame's pixels are the window picture's pixels, and
hands out frames as pictures the area loop can check like the driver's (``frame_source.Shot``).

The stream captures the window by itself (``MODE`` "window"): its own pixels, as the driver's picture is (the driver
captures the window by itself too, so a window of another app over it shows in neither). That keeps openSkydive's own
overlays out of the frames without hiding them from capture's cost: a region stream (the window's place on screen,
"region", kept to compare) of a screen that shows a capture-protected window made every look ~55 ms slower on the
desktop. Either tracks the window's place: a frame taken after it moved or changed size is not used.

What a window's own pixels cannot show is another window over the area. The helper reads that from the window list
every 10 ms (``screen_stream.Cover``: every window in front of this one that overlaps the area counts, transparent or
not, except openSkydive's click-through overlays; whether the area is all on one display; whether the window was on
screen at all), and the loop asks :meth:`WindowStream.cover`
before every click. A read older than ``COVER_GAP`` is not taken for "nothing over it": the system is asked once more
(``screen_stream.read_cover``), and with no answer within ``COVER_WAIT`` the loop stops.

What it is not: the text in the window (no text recognition here) and the window's title. The loop still reads the
window from the driver for those, in the background (``watch_area.CHECK_EVERY``).

Everything here blocks (a subprocess, a wait on shared memory): the loop calls it through its ``run``.
"""

import re
import subprocess
import time

from . import screen_stream
from .frame_source import Shot
from .window_frames import app_of

SIZE_SLACK = 2  # px a frame may differ from the window picture's size each way (rounding); more: not the window
# s taken off a frame's arrival for its time: ScreenCaptureKit's delivery before the helper got it, which it does not
# report (its capture time is the refresh the frame goes on glass, often after arrival). One refresh at 60 Hz.
DELIVERY = 1 / 60
MODE = "window"  # what the stream captures: "region" (its place on screen) or "window" (the window by itself)
# s since the stream's latest confirmation beyond which it vouches for nothing: its callbacks have stopped. On a still
# region ScreenCaptureKit confirms ~26 times a second (screen-stream session: gap p50 32 ms).
CONFIRM_GAP = 0.1
# s since the helper's latest read of the app in front began beyond which its answer is not used: the loop then
# asks the system itself (``foreground``), as without a stream. The helper reads Launch Services anew every 10 ms
# (the source lsappinfo reads); the per-click lsappinfo read it replaces took ~14 ms on the desktop.
FRONT_GAP = 0.05
# s since the helper's latest read of the windows over the area began beyond which it is not taken for "nothing over
# it": the system is asked instead (``screen_stream.read_cover``, the helper run once: ~30 ms), and an answer that takes
# longer than COVER_WAIT s stops the loop. The helper reads the window list anew every 10 ms (~0.2 ms a read).
COVER_GAP = 0.05
COVER_WAIT = 0.5
# openSkydive's own windows a click goes through (src-tauri/src/app.rs: the edge ring's strips and the guide ink, both
# kept click-through): the only windows over the area that do not count. Its bar, questions and mascot take clicks.
OVERLAY_TITLES = ("openSkydive ring", "openSkydive ink")
def match_window(windows: list[dict], app: str, title: str, content: tuple[int, int]) -> tuple[dict, float] | str:
    """The one normal on-screen window of ``app`` with ``title`` whose size gives the driver's picture ``content``
    (at the scale the driver shrinks large windows by), and that scale; or why there is not exactly one.

    A window whose title cannot be read (empty: the helper's listing without Screen Recording for the process that
    runs it, as on the desktop run) is matched by app and size alone, still exactly one. A wrong one would not get
    past the loop's check of the first frame against the driver's picture."""
    found = []
    for window in windows:
        if window.get("layer", 0) != 0 or not window.get("on_screen", True):
            continue
        if str(window.get("app", "")).casefold() != app.casefold() or window.get("title") not in (title, ""):
            continue
        size = (float(window.get("width", 0)), float(window.get("height", 0)))
        if min(size) <= 0:
            continue
        scale = screen_stream.picture_scale(content, size)
        if abs(size[0] * scale - content[0]) <= SIZE_SLACK and abs(size[1] * scale - content[1]) <= SIZE_SLACK:
            found.append((window, scale))
    if len(found) == 1:
        return found[0]
    return (f"{len(found)} windows of {app} with that title and size are on screen" if found
            else f"no on-screen window of {app} with that title and size ({_sizes(windows, app)} for "
                 f"{content[0]}x{content[1]})")


def _sizes(windows: list[dict], app: str) -> str:
    """The app's windows' sizes and layers, for why none matched (no titles: the window's own text)."""
    sizes = [f"{w.get('width', 0):g}x{w.get('height', 0):g}" + ("" if w.get("layer", 0) == 0 else f" layer {w['layer']}")
             + ("" if w.get("on_screen", True) else " off screen")
             for w in windows if str(w.get("app", "")).casefold() == app.casefold()]
    return ", ".join(sizes) or "none of its windows listed"


class WindowStream:
    """One stream of the agreed window's place on screen (a ``frame_source.FrameSource``)."""

    def __init__(self, stream, content: tuple[int, int], now_ns=screen_stream.now_ns, monotonic=time.monotonic,
                 ask_cover=None):
        self._stream = stream
        self._ask_cover = ask_cover  # () -> screen_stream.Cover, read from the system now (may raise)
        self._content = content
        self._now_ns = now_ns
        self._monotonic = monotonic
        self._start = getattr(stream, "start_window", None)  # where the window was when the stream started
        self._last: tuple[int, object] | None = None  # the newest frame handed out: its seq and image

    def next(self, after: int, wait: float) -> Shot | str | None:
        """The newest frame after ``after``; None when none came within ``wait`` s (a still screen); or why the
        stream cannot be used any more."""
        try:
            frame = self._stream.wait_newer(after, timeout=wait)
        except screen_stream.ScreenStreamError as error:
            return f"the screen stream stopped: {error}"
        if frame is None:
            return None
        moved = screen_stream.window_change(self._start, getattr(frame, "window", None))
        if moved is not None:  # its pixels are not where the window picture's are
            return f"a frame was taken after this: {moved}"
        image = frame.image()
        width, height = self._content
        if image.size != (width, height):
            if abs(image.width - width) > SIZE_SLACK or abs(image.height - height) > SIZE_SLACK:
                return f"the screen stream's frame is {image.width}x{image.height} px, not the window's {width}x{height}"
            image = image.resize((width, height))
        since = max(0.0, (self._now_ns() - frame.arrival_ns) / 1e9)
        self._last = (frame.seq, image)
        return Shot(image, self._monotonic() - since - DELIVERY, frame.seq)

    def again(self, seq: int) -> Shot | None:
        """Frame ``seq`` (the newest handed out) once more, timed at the stream's latest confirmation that the screen
        still showed it; None when there is none to vouch for it.

        Only the helper's record of an explicit ScreenCaptureKit callback counts, *complete* or *idle* ("nothing
        changed since the last frame"), and only one for this very frame (a newer frame means the screen changed).
        Its time is the callback's arrival, less ``DELIVERY`` as for a frame. None as well when the latest is more than
        ``CONFIRM_GAP`` s old (the callbacks stopped: the stream may be stalled), when the window moved or changed
        size, or when the stream cannot be read: the loop then reads the driver, as with no source."""
        if self._last is None or self._last[0] != seq:
            return None
        confirmed = getattr(self._stream, "confirmed", None)
        try:
            latest = confirmed() if confirmed is not None else None
            moved = self._stream.window_change()
        except screen_stream.ScreenStreamError:
            return None
        if latest is None or latest.seq != seq or moved is not None:
            return None
        since = (self._now_ns() - latest.ns) / 1e9
        if since < 0 or since > CONFIRM_GAP:
            return None
        return Shot(self._last[1], self._monotonic() - since - DELIVERY, seq)

    def front(self) -> tuple[bool, int | None]:
        """The app in front, as ``foreground.MacForeground.front`` gives it (its pid; None for openSkydive's own bar
        or none), from the helper's latest read: ``(True, pid)``. ``(False, None)`` when the helper cannot vouch for
        it (no read yet, the latest older than ``FRONT_GAP``, the stream unreadable): ask the system instead."""
        read = getattr(self._stream, "front", None)
        try:
            latest = read() if read is not None else None
        except screen_stream.ScreenStreamError:
            return False, None
        if latest is None:
            return False, None
        since = (self._now_ns() - latest.ns) / 1e9
        if since < 0 or since > FRONT_GAP:
            return False, None
        return True, (None if latest.own or latest.pid <= 0 else latest.pid)

    def cover(self) -> tuple[bool, str | None, float]:
        """Whether another window is over the area, and how old that answer is (s since its read began):
        ``(True, None, age)`` nothing is (a helper read at most ``COVER_GAP`` old, or the system asked now);
        ``(True, why, age)`` one is, or the area is not all on one display; ``(False, why, age)`` it cannot be told:
        the window was not on screen, or there is no fresh read from the helper and no answer from the system within
        ``COVER_WAIT``."""
        read = getattr(self._stream, "cover", None)
        try:
            latest = read() if read is not None else None
        except screen_stream.ScreenStreamError:  # unreadable (a torn read, a closed stream): the system is asked
            latest = None
        if latest is not None:
            since = (self._now_ns() - latest.ns) / 1e9
            if 0 <= since <= COVER_GAP:
                return self._said(latest, since)
        if self._ask_cover is None:
            return False, "the windows over the area were not read", 0.0
        started = self._now_ns()
        try:
            asked = self._ask_cover()
        except (screen_stream.ScreenStreamError, OSError, subprocess.SubprocessError) as error:
            return False, f"the windows over the area could not be read ({type(error).__name__})", 0.0
        return self._said(asked, max(0.0, (self._now_ns() - started) / 1e9))

    @staticmethod
    def _said(read: screen_stream.Cover, age: float) -> tuple[bool, str | None, float]:
        return read.state != screen_stream.COVER_NO_WINDOW, read.why(), age

    def window_change(self) -> str | None:
        return self._stream.window_change()

    def close(self) -> None:
        self._stream.close()


def cover_area(window: dict, scale: float, area: tuple[int, int, int, int] | None) -> tuple[float, float, float, float]:
    """The area (``x0, y0, x1, y1`` in the driver's window picture pixels) in screen points: ``(x, y, w, h)``. No
    area: the whole window."""
    if area is None:
        return (float(window["x"]), float(window["y"]), float(window["width"]), float(window["height"]))
    x0, y0, x1, y1 = area
    return (window["x"] + x0 / scale, window["y"] + y0 / scale, (x1 - x0) / scale, (y1 - y0) / scale)


def open_window_stream(caption: str, title: str, content: tuple[int, int], area=None, *, module=screen_stream,
                       mode: str = MODE) -> WindowStream | str:
    """A stream of the window the driver's picture (``caption``, ``title``, ``content``) is of, started; or why not.
    ``area`` (``x0, y0, x1, y1`` in the picture's pixels) is where other windows are looked for (no area: the whole
    window)."""
    why = module.offered()
    if why is not None:
        return why
    app = app_of(caption)
    if app is None:
        return "the driver's picture does not name its app"
    try:
        found = match_window(module.list_windows(), app, title, content)
        if isinstance(found, str):
            return found
        window, scale = found
        region = (window["x"], window["y"], window["width"], window["height"]) if mode == "region" else None
        from .foreground import OWN_BUNDLE_ID

        over = cover_area(window, scale, area)
        stream = module.ScreenStream(region=region, window_id=window["id"], scale=scale, front_own=OWN_BUNDLE_ID,
                                     cover_area=over, cover_own=OWN_BUNDLE_ID, cover_pass=OVERLAY_TITLES)
        stream.start()
    except (module.ScreenStreamError, OSError, ValueError, subprocess.SubprocessError) as error:  # no permission, no helper, a bad answer
        return f"the screen stream could not start: {error}"
    window_id = window["id"]
    return WindowStream(stream, content, ask_cover=lambda: module.read_cover(
        window_id, over, OWN_BUNDLE_ID, timeout=COVER_WAIT, passes=OVERLAY_TITLES))
