"""Where a guide step points on screen.

The agent names a spot as `computer.point((x, y))` in pixels of the last desktop screenshot it was
given, which is usually smaller than the screen. Scaling by screen size over screenshot size puts the
overlay's circle on that spot.
"""

import base64
import binascii
import ctypes
import logging
import re
import struct
import sys
from typing import Any

log = logging.getLogger(__name__)

_NUMBER = r"\s*(-?\d+(?:\.\d+)?)\s*"
# A spot named with computer.point((x, y)), or moved later with p.at((x, y)); the last one counts.
_POINT = re.compile(rf"(?:computer\.point|\.at)\(\({_NUMBER},{_NUMBER}\)")
# The SDK's desktop read says where the screen sits in the picture, e.g. "Display 1" (0, 0, 1982, 1115).
_DISPLAY = re.compile(rf'"Display \d+" \({_NUMBER},{_NUMBER},{_NUMBER},{_NUMBER}\)')
# A step that already knows its spot in screen points says so in a comment (fast_agent.py).
_SCREEN_POINT = re.compile(rf"# screen point \({_NUMBER},{_NUMBER}\)")
_DESKTOP_READ = re.compile(r"computer\.read\s*\(")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# The SDK draws coordinate rulers along the right and bottom of each desktop picture it gives the
# agent (computer_use_engine.visual.rulers.MARGINS); the screen fills the rest.
RULERS = (64, 38)

Box = tuple[float, float, float, float]

Size = tuple[float, float]


def point_in(code: str) -> tuple[float, float] | None:
    """The spot a step names in screenshot pixels, when it is written out as numbers."""
    matches = _POINT.findall(code)
    return (float(matches[-1][0]), float(matches[-1][1])) if matches else None


def screen_point_in(code: str) -> tuple[float, float] | None:
    """The spot a step names in screen points, which needs no screenshot to place."""
    match = _SCREEN_POINT.search(code)
    return (float(match.group(1)), float(match.group(2))) if match else None


def png_size(data: str) -> tuple[int, int] | None:
    """Width and height from the header of a base64 PNG."""
    try:
        head = base64.b64decode(data[:64] + "=" * (-len(data[:64]) % 4))
    except (binascii.Error, ValueError):
        return None
    if not head.startswith(_PNG_SIGNATURE) or head[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", head[16:24])
    return (width, height) if width and height else None


def image_size(result: Any) -> tuple[int, int] | None:
    """The size of the first PNG image anywhere in a tool's result."""
    if isinstance(result, str):
        return png_size(result) if result.startswith("iVBOR") else None
    if isinstance(result, dict):
        values = list(result.values())
    elif isinstance(result, (list, tuple)):
        values = list(result)
    else:
        return None
    for value in values:
        size = image_size(value)
        if size is not None:
            return size
    return None


def _images(result: Any):
    """Every image block in a tool's result, in order."""
    if isinstance(result, dict):
        if result.get("type") == "image":
            yield result
        for value in result.values():
            yield from _images(value)
    elif isinstance(result, (list, tuple)):
        for value in result:
            yield from _images(value)


def _scope(block: dict) -> str | None:
    meta = block.get("_meta")
    inner = meta.get("computer-use") if isinstance(meta, dict) else None
    scope = inner.get("observationScope") if isinstance(inner, dict) else None
    return scope if isinstance(scope, str) else None


def _texts(result: Any):
    if isinstance(result, dict):
        if result.get("type") == "text" and isinstance(result.get("text"), str):
            yield result["text"]
        for value in result.values():
            yield from _texts(value)
    elif isinstance(result, (list, tuple)):
        for value in result:
            yield from _texts(value)


def screen_box(code: str, result: Any) -> Box | None:
    """Where the main screen sits in this result's desktop picture, in picture pixels.

    Taken from the SDK's own description when it gives one, else the picture less its rulers.
    """
    size = desktop_size(code, result)
    if size is None:
        return None
    for text in _texts(result):
        match = _DISPLAY.search(text)
        if match:
            x, y, width, height = (float(value) for value in match.groups())
            if width > 0 and height > 0:
                return (x, y, width, height)
    return (0.0, 0.0, float(size[0] - RULERS[0]), float(size[1] - RULERS[1]))


def desktop_size(code: str, result: Any) -> tuple[int, int] | None:
    """The size of a whole-desktop capture in this result, if it holds one.

    The SDK marks each capture with its scope; a capture of one window has its own coordinates and
    must not set the scale. Without a mark, a `computer.read` call is taken to be the desktop.
    """
    for block in _images(result):
        scope = _scope(block)
        if scope == "desktop" or (scope is None and _DESKTOP_READ.search(code)):
            size = png_size(str(block.get("data") or ""))
            if size is not None and size[0] > RULERS[0] and size[1] > RULERS[1]:
                return size
    return None


class Pointer:
    """Keeps the size of the last desktop screenshot and turns its points into screen points."""

    def __init__(self, screen: Size | None):
        self._screen = screen
        self._image: Box | None = None

    def saw(self, code: str, result: Any) -> None:
        """A tool call finished; if it was a desktop screenshot, its size sets the scale."""
        self._image = screen_box(code, result) or self._image

    def place(self, code: str) -> tuple[float, float] | None:
        spot = screen_point_in(code)
        if spot is not None:
            return spot
        point = point_in(code)
        if point is None or self._image is None or self._screen is None:
            log.info(
                "Guide step not placed: point %s, screenshot %s, screen %s",
                "found" if point else "missing", self._image, self._screen,
            )
            return None
        x, y, width, height = self._image
        return ((point[0] - x) * self._screen[0] / width, (point[1] - y) * self._screen[1] / height)


class _Rect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]


def screen_size() -> Size | None:
    """The main screen's size in points, the units the overlay draws in; None where unknown."""
    try:
        if sys.platform == "darwin":
            graphics = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            graphics.CGMainDisplayID.restype = ctypes.c_uint32
            graphics.CGDisplayBounds.restype = _Rect
            graphics.CGDisplayBounds.argtypes = (ctypes.c_uint32,)
            bounds = graphics.CGDisplayBounds(graphics.CGMainDisplayID())
            return (bounds.w, bounds.h)
        if sys.platform == "win32":
            metrics = ctypes.WinDLL("user32").GetSystemMetrics
            return (float(metrics(0)), float(metrics(1)))
        if sys.platform.startswith("linux"):
            return _x11_screen_size()
    except (OSError, AttributeError):
        return None
    return None


def _x11_screen_size() -> Size | None:
    # ponytail: the whole X screen in pixels, right for one monitor at scale 1; XRandR's primary output and GDK_SCALE otherwise.
    x11 = ctypes.CDLL("libX11.so.6")
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = (ctypes.c_char_p,)
    x11.XDefaultScreen.argtypes = (ctypes.c_void_p,)
    x11.XDisplayWidth.argtypes = x11.XDisplayHeight.argtypes = (ctypes.c_void_p, ctypes.c_int)
    x11.XCloseDisplay.argtypes = (ctypes.c_void_p,)
    display = x11.XOpenDisplay(None)
    if not display:
        return None
    try:
        screen = x11.XDefaultScreen(display)
        return (float(x11.XDisplayWidth(display, screen)), float(x11.XDisplayHeight(display, screen)))
    finally:
        x11.XCloseDisplay(display)
