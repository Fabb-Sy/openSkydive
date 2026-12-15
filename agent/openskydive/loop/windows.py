"""Which window is on top at a screen point: CoreGraphics' window list through ctypes.

``CGWindowListCopyWindowInfo`` returns on-screen windows front to back. Owner pid, window
number, layer and bounds need no permission. Window *titles* need Screen Recording; only
:func:`window_titles` reads them, and only for the processes it is given (the scoped app's). Coordinates are global screen points, top-left origin: the space of
``Frame.region`` and of the driver's clicks.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass

_cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
_cg = ctypes.CDLL(ctypes.util.find_library("CoreGraphics"))

_vp = ctypes.c_void_p
_cf.CFArrayGetCount.restype = ctypes.c_long
_cf.CFArrayGetCount.argtypes = [_vp]
_cf.CFArrayGetValueAtIndex.restype = _vp
_cf.CFArrayGetValueAtIndex.argtypes = [_vp, ctypes.c_long]
_cf.CFDictionaryGetValue.restype = _vp
_cf.CFDictionaryGetValue.argtypes = [_vp, _vp]
_cf.CFNumberGetValue.restype = ctypes.c_bool
_cf.CFNumberGetValue.argtypes = [_vp, ctypes.c_int, _vp]
_cf.CFStringCreateWithCString.restype = _vp
_cf.CFStringCreateWithCString.argtypes = [_vp, ctypes.c_char_p, ctypes.c_uint32]
_cf.CFRelease.argtypes = [_vp]
_cf.CFStringGetCString.restype = ctypes.c_bool
_cf.CFStringGetCString.argtypes = [_vp, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
_cg.CGWindowListCopyWindowInfo.restype = _vp
_cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]


class _CGRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]


_cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
_cg.CGRectMakeWithDictionaryRepresentation.argtypes = [_vp, ctypes.POINTER(_CGRect)]

_ON_SCREEN_ONLY = 1 << 0
_EXCLUDE_DESKTOP = 1 << 4
_UTF8 = 0x08000100
_SINT64 = 4


def _key(name: str):
    return _cf.CFStringCreateWithCString(None, name.encode(), _UTF8)  # kept for the process lifetime


_K_PID, _K_NUM, _K_LAYER, _K_BOUNDS = (_key(k) for k in ("kCGWindowOwnerPID", "kCGWindowNumber", "kCGWindowLayer", "kCGWindowBounds"))
_K_NAME = _key("kCGWindowName")


@dataclass(frozen=True)
class Window:
    pid: int
    number: int
    layer: int
    bounds: tuple[float, float, float, float]  # x, y, w, h in points

    def contains(self, x: float, y: float) -> bool:
        bx, by, bw, bh = self.bounds
        return bx <= x < bx + bw and by <= y < by + bh


def _int(d, key) -> int:
    v = _cf.CFDictionaryGetValue(d, key)
    out = ctypes.c_int64(0)
    if v:
        _cf.CFNumberGetValue(v, _SINT64, ctypes.byref(out))
    return out.value


def on_screen_windows() -> list[Window]:
    """On-screen windows, front to back (desktop elements excluded)."""
    arr = _cg.CGWindowListCopyWindowInfo(_ON_SCREEN_ONLY | _EXCLUDE_DESKTOP, 0)
    if not arr:
        return []
    try:
        out = []
        for i in range(_cf.CFArrayGetCount(arr)):
            d = _cf.CFArrayGetValueAtIndex(arr, i)
            r = _CGRect()
            b = _cf.CFDictionaryGetValue(d, _K_BOUNDS)
            if not b or not _cg.CGRectMakeWithDictionaryRepresentation(b, ctypes.byref(r)):
                continue
            out.append(Window(_int(d, _K_PID), _int(d, _K_NUM), _int(d, _K_LAYER), (r.x, r.y, r.w, r.h)))
        return out
    finally:
        _cf.CFRelease(arr)


def window_titles(pids) -> dict[int, str]:
    """Titles of the on-screen windows of these processes only, by window number ("" if none)."""
    pids = set(pids)
    arr = _cg.CGWindowListCopyWindowInfo(_ON_SCREEN_ONLY | _EXCLUDE_DESKTOP, 0)
    if not arr:
        return {}
    out: dict[int, str] = {}
    buf = ctypes.create_string_buffer(1024)
    try:
        for i in range(_cf.CFArrayGetCount(arr)):
            d = _cf.CFArrayGetValueAtIndex(arr, i)
            if _int(d, _K_PID) not in pids:
                continue
            v = _cf.CFDictionaryGetValue(d, _K_NAME)
            ok = bool(v) and _cf.CFStringGetCString(v, buf, len(buf), _UTF8)
            out[_int(d, _K_NUM)] = buf.value.decode("utf-8", "replace") if ok else ""
        return out
    finally:
        _cf.CFRelease(arr)


# Layers above normal windows that are allowed to sit over the benchmark without stopping the
# run because they never receive clicks: none. Any window at the point counts (a notification
# banner, a floating panel, the Dock's layer would all take the click).


def topmost_at(x: float, y: float, windows: list[Window] | None = None) -> Window | None:
    """The frontmost window of any layer that contains the point, or None."""
    for w in windows if windows is not None else on_screen_windows():
        if w.layer >= 0 and w.contains(x, y) and w.bounds[2] > 1 and w.bounds[3] > 1:
            return w
    return None
