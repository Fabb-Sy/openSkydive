"""An element click sent as a point click at the element's centre, when that is safe.

Measured on the real screen: the driver's element click costs 200-520 ms a step, a click at a
screen point about 100 ms. The tree read that numbers the elements also carries each element's
bounds (``geometry.bounds``, space ``macos:screen``: global screen points, top-left origin, the
space of ``click(at=...)``), so the centre is known without another driver call.

A coordinate is only as good as the moment it was read. :func:`choose` keeps the element path
unless every one of these holds, and says why otherwise:

* the bounds are there, valid and not empty, and the element is enabled;
* the centre lies inside the scoped window;
* that window is on top at the centre (the window guard);
* the screen inside the bounds still shows what it showed in the frame taken just before the tree
  was read: nothing moved, appeared or scrolled there since (:func:`changed_inside`).

"Still shows" is not "bit for bit": measured on macOS 26, one click in Calculator shifts 2-3% of
the pixels of *every* key by at most 2 levels of 255 for good (the glass shading follows the
pointer), and a pressed key leaves up to 13 levels on its neighbours. Such a shift moves nothing.
So a pixel counts as changed when a channel differs by more than :data:`LEVEL_TOLERANCE`, and one
such pixel is enough to be stale; and so that a faint change over the whole element is not let
through (a sheet starting to fade in), at most :data:`FAINT_SHARE` of the pixels may differ at all.

What this cannot see: another part of the same window drawn over the element with pixels that have
not changed since the observation (an element scrolled under a fixed header that the tree still
reports at its unclipped place). The step's own check catches the wrong effect, not the click.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

import numpy as np

Bounds = tuple[float, float, float, float]  # x, y, width, height in global screen points

# A channel difference up to this many levels (of 255) is shading, not content (see above).
LEVEL_TOLERANCE = 16
# More than this share of the element's pixels differing at all, however faintly, is a change.
FAINT_SHARE = 0.10

_BOUNDS = re.compile(r'"geometry\.bounds": (\{[^}]*\})')
_DISABLED = re.compile(r'"states\.enabled": false')


def element_number(element: str) -> int | None:
    """``"<app selector>#<number>"`` (or the bare number) -> the number."""
    num = element.rpartition("#")[2]
    return int(num) if num.isdigit() else None


def element_bounds(read_obs: Any, element: str | None,
                   require_enabled: bool = False) -> tuple[Bounds | None, str | None]:
    """(bounds, None) of a tree element from the details of the read that numbered it, or
    (None, why not). No driver call: the details were captured with the read."""
    if read_obs is None or not element:
        return None, "no tree read to take bounds from"
    n = element_number(element)
    if n is None:
        return None, f"element {element!r} has no number"
    try:
        text = read_obs.read_details(element=n).text
    except Exception as e:  # noqa: BLE001 - no details: no point
        return None, f"no details for the element ({type(e).__name__})"
    m = _BOUNDS.search(text)
    if not m:
        return None, "the element has no bounds"
    b = json.loads(m.group(1))
    if b.get("space", "macos:screen") != "macos:screen":
        return None, f"bounds are in {b.get('space')!r}, not screen points"
    if b.get("valid") is False:
        return None, "the element's bounds are not valid"
    try:
        bounds = (float(b["x"]), float(b["y"]), float(b["width"]), float(b["height"]))
    except (KeyError, TypeError, ValueError):
        return None, "the element's bounds are incomplete"
    if require_enabled and _DISABLED.search(text):
        return None, "the element is not enabled"
    return bounds, None


def center(bounds: Bounds) -> tuple[float, float]:
    x, y, w, h = bounds
    return (round(x + w / 2, 1), round(y + h / 2, 1))


def _pixel_box(frame, bounds: Bounds) -> tuple[int, int, int, int] | None:
    """The part of ``bounds`` inside ``frame``, as a pixel box (x0, y0, x1, y1); None if empty."""
    h, w = frame.pixels.shape[:2]
    rx, ry = frame.region[:2]
    sx, sy = frame.scale
    x, y, bw, bh = bounds
    x0, y0 = max(0, int(np.floor((x - rx) * sx))), max(0, int(np.floor((y - ry) * sy)))
    x1, y1 = min(w, int(np.ceil((x + bw - rx) * sx))), min(h, int(np.ceil((y + bh - ry) * sy)))
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def changed_inside(before, now, bounds: Bounds) -> str | None:
    """Why the screen inside ``bounds`` cannot be said to show the same thing in both frames, or
    None when it does (identical, or shading only: see the module docstring)."""
    if before is None or now is None:
        return "no frame to compare with the observation"
    if tuple(before.region) != tuple(now.region) or tuple(before.scale) != tuple(now.scale) \
            or before.pixels.shape != now.pixels.shape:
        return "the captured window moved or was resized since the observation"
    if now.seq == before.seq:
        return None  # the stream delivers a frame only when the screen changes
    box = _pixel_box(now, bounds)
    if box is None:
        return "the element is outside the captured window"
    x0, y0, x1, y1 = box
    d = np.abs(before.pixels[y0:y1, x0:x1, :3].astype(np.int16) - now.pixels[y0:y1, x0:x1, :3]).max(axis=-1)
    clear = int(np.count_nonzero(d > LEVEL_TOLERANCE))
    if clear:
        return f"the screen inside the element changed since the observation ({clear} px)"
    faint = np.count_nonzero(d) / d.size
    if faint > FAINT_SHARE:
        return f"the screen inside the element changed faintly all over since the observation ({faint:.0%} of it)"
    return None


def choose(element: str, *, read_obs: Any, region: Bounds, before: Any, now: Any,
           covered: Callable[[list[tuple[float, float]]], str | None] | None) -> tuple[tuple[float, float] | None, str]:
    """Where to click ``element`` as a point, or (None, why the element path is used instead)."""
    bounds, why = element_bounds(read_obs, element, require_enabled=True)
    if bounds is None:
        return None, why
    if bounds[2] <= 0 or bounds[3] <= 0:
        return None, "the element has zero size (not shown)"
    pt = center(bounds)
    rx, ry, rw, rh = region
    if not (rx <= pt[0] < rx + rw and ry <= pt[1] < ry + rh):
        return None, f"the element's centre ({pt[0]:.0f}, {pt[1]:.0f}) is outside the scoped window"
    stale = changed_inside(before, now, bounds)
    if stale is not None:
        return None, stale
    if covered is not None:
        bad = covered([pt])
        if bad is not None:
            return None, f"the window is not on top at the centre: {bad}"
    return pt, "bounds from the observation, screen unchanged inside them"
