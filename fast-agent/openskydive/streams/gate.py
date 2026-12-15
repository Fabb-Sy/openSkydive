"""Generic change gate: did the frame change, and where.

It only decides whether the model needs to be asked again. Pure image differencing:
nothing here knows about colours, layouts or targets.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Change:
    changed: bool
    bbox: tuple[int, int, int, int] | None  # (x0, y0, x1, y1) in frame pixels, end-exclusive


NO_CHANGE = Change(False, None)


def _as_u32(px: np.ndarray) -> np.ndarray:
    """(h, w, 4) uint8 -> (h, w) uint32 view, one compare per pixel."""
    return np.ascontiguousarray(px).view(np.uint32)[..., 0]


def _span(mask_1d: np.ndarray) -> tuple[int, int] | None:
    idx = np.flatnonzero(mask_1d)
    return (int(idx[0]), int(idx[-1]) + 1) if idx.size else None


def detect_change(prev: np.ndarray, cur: np.ndarray, threshold: int = 0, step: int = 1) -> Change:
    """Compare two ``(h, w, 4)`` uint8 frames.

    A pixel counts as changed when any channel differs by more than ``threshold``
    (0 = any difference). ``step`` > 1 compares only every ``step``-th row and column, which
    is about ``step``² times cheaper but can miss changes smaller than ``step`` pixels; the box is
    then widened to whole ``step``-sized cells.
    """
    if prev.shape != cur.shape:
        h, w = cur.shape[:2]
        return Change(True, (0, 0, w, h))
    a = _as_u32(prev)[::step, ::step]
    b = _as_u32(cur)[::step, ::step]
    mask = a != b
    rows = _span(mask.any(axis=1))
    if rows is None:
        return NO_CHANGE
    y0, y1 = rows
    cols = _span(mask[y0:y1].any(axis=0))
    x0, x1 = cols
    if threshold > 0:
        # Only the region that differs at all is checked against the threshold.
        pa = prev[::step, ::step][y0:y1, x0:x1]
        pb = cur[::step, ::step][y0:y1, x0:x1]
        d = np.maximum(pa, pb)
        d -= np.minimum(pa, pb)  # |a - b| per byte without leaving uint8
        # Any of the 4 bytes over threshold <=> the pixel's 4 booleans, read as uint32, != 0.
        m = (d > threshold).view(np.uint32)[..., 0] != 0
        r = _span(m.any(axis=1))
        if r is None:
            return NO_CHANGE
        c = _span(m[r[0]:r[1]].any(axis=0))
        y0, y1, x0, x1 = y0 + r[0], y0 + r[1], x0 + c[0], x0 + c[1]
    h, w = cur.shape[:2]
    return Change(True, (x0 * step, y0 * step, min(x1 * step, w), min(y1 * step, h)))


class ChangeGate:
    """Keeps the previous frame and reports the change of each new one against it."""

    def __init__(self, threshold: int = 0, step: int = 1):
        self.threshold = threshold
        self.step = step
        self._prev: np.ndarray | None = None

    def update(self, pixels: np.ndarray) -> Change:
        """Compare with the previous frame and remember this one.

        Pass an array that stays unchanged (a copied frame), not a zero-copy view.
        """
        prev, self._prev = self._prev, pixels
        if prev is None:
            h, w = pixels.shape[:2]
            return Change(True, (0, 0, w, h))
        return detect_change(prev, pixels, self.threshold, self.step)
