"""The area mode's pictures from a screen stream (macOS): the agreed window's place on screen as it shows.

One driver read per click costs about 300 ms, which leaves no room in ``watch_area.MAX_AGE`` for the model and the
click. A stream of the window's place on screen (``screen_stream``, ScreenCaptureKit) has a new frame within a few
ms of every change. This module finds the window the driver read (its app, title and size: exactly one, never a
guess), starts the stream at the driver picture's scale, so a frame's pixels are the window picture's pixels, and
hands out frames as pictures the area loop can check like the driver's (``Shot``).

What it is not: the text in the window (no text recognition here) and the window's title. The loop still reads the
window from the driver for those, in the background (``watch_area.CHECK_EVERY``).

Everything here blocks (a subprocess, a wait on shared memory): the loop calls it through its ``run``.
"""

import re
import subprocess
from dataclasses import dataclass
from typing import Any

from . import screen_stream

SIZE_SLACK = 2  # px a frame may differ from the window picture's size each way (rounding); more: not the window
_APP = re.compile(r"App: ([^\n,]+)")


@dataclass(frozen=True)
class Shot:
    image: Any  # RGB, the window's part of the picture, in the driver picture's px (no rulers)
    age: float  # s from when the helper got the frame to now
    seq: int


def app_of(caption: str) -> str | None:
    """The app a driver picture is of, as its caption names it (``Window 0: "Title", App: X``)."""
    found = _APP.search(caption or "")
    return found.group(1).strip() if found else None


def match_window(windows: list[dict], app: str, title: str, content: tuple[int, int]) -> tuple[dict, float] | str:
    """The one normal on-screen window of ``app`` with ``title`` whose size gives the driver's picture ``content``
    (at the scale the driver shrinks large windows by), and that scale; or why there is not exactly one."""
    found = []
    for window in windows:
        if window.get("layer", 0) != 0 or not window.get("on_screen", True):
            continue
        if str(window.get("app", "")).casefold() != app.casefold() or window.get("title") != title:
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
            else f"no on-screen window of {app} with that title and size")


class WindowStream:
    """One stream of the agreed window's place on screen. ``next`` and ``close`` block."""

    def __init__(self, stream, content: tuple[int, int], now_ns=screen_stream.now_ns):
        self._stream = stream
        self._content = content
        self._now_ns = now_ns

    def next(self, after: int, wait: float) -> Shot | str | None:
        """The newest frame after ``after``; None when none came within ``wait`` s (a still screen); or why the
        stream cannot be used any more."""
        try:
            frame = self._stream.wait_newer(after, timeout=wait)
        except screen_stream.ScreenStreamError as error:
            return f"the screen stream stopped: {error}"
        if frame is None:
            return None
        image = frame.image()
        width, height = self._content
        if image.size != (width, height):
            if abs(image.width - width) > SIZE_SLACK or abs(image.height - height) > SIZE_SLACK:
                return f"the screen stream's frame is {image.width}x{image.height} px, not the window's {width}x{height}"
            image = image.resize((width, height))
        return Shot(image, max(0.0, (self._now_ns() - frame.arrival_ns) / 1e9), frame.seq)

    def window_change(self) -> str | None:
        return self._stream.window_change()

    def close(self) -> None:
        self._stream.close()


def open_window_stream(caption: str, title: str, content: tuple[int, int], *, module=screen_stream) -> WindowStream | str:
    """A stream of the window the driver's picture (``caption``, ``title``, ``content``) is of, started; or why not."""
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
        region = (window["x"], window["y"], window["width"], window["height"])
        stream = module.ScreenStream(region=region, window_id=window["id"], scale=scale)
        stream.start()
    except (module.ScreenStreamError, OSError, ValueError, subprocess.SubprocessError) as error:  # no permission, no helper, a bad answer
        return f"the screen stream could not start: {error}"
    return WindowStream(stream, content)
