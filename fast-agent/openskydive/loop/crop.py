"""Where to look: crop the frame to what changed since the last decision, at native resolution.

The crop only narrows the model's view; the model still decides the click from the pixels it is
given. Everything here is generic image handling (pixel differences, connected areas, rectangles):
nothing knows about grids, colours or targets.

* The changed area is the difference between the current frame and the frame the previous
  decision was made on, so it is the union of every change since then (a thing disappearing and
  another appearing may land in different frames).
* ``union``: one crop around all of it. ``components``: one crop per separate changed area, the
  engine is asked on each and the most confident answer wins (one engine pass per area).
* Fallback to the full frame: no previous frame, nothing changed, the changed area is a large
  share of the frame, or the answer on the crop is low-confidence or on the crop's border.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

Rect = tuple[int, int, int, int]  # x0, y0, x1, y1 in frame pixels, end-exclusive


def _span(lo: int, hi: int, size: int, limit: int) -> tuple[int, int]:
    """Grow or shrink [lo, hi) to ``size`` around its centre, shifted to fit in [0, limit)."""
    size = min(size, limit)
    c = (lo + hi) / 2
    a = int(round(c - size / 2))
    a = max(0, min(a, limit - size))
    return a, a + size


def plan_crop(bbox: Rect, width: int, height: int, margin: int = 32, min_side: int = 224, multiple: int = 28) -> Rect:
    """The crop for a changed box: padded by ``margin``, at least ``min_side`` per side, each side a
    multiple of ``multiple`` (so the model does not resize it), inside the frame. Where the frame is
    smaller than that, the crop is the whole frame along that axis."""
    x0, y0, x1, y1 = bbox
    out = []
    for lo, hi, limit in ((x0, x1, width), (y0, y1, height)):
        need = max(hi - lo + 2 * margin, min_side)
        size = -(-need // multiple) * multiple
        out.append(_span(lo, hi, size, limit))
    (ax, bx), (ay, by) = out
    return ax, ay, bx, by


def changed_mask(ref: np.ndarray, cur: np.ndarray, step: int = 4) -> np.ndarray:
    """Coarse mask (one cell per ``step`` x ``step`` pixels sampled at its corner) of pixels that differ."""
    a = np.ascontiguousarray(ref).view(np.uint32)[..., 0][::step, ::step]
    b = np.ascontiguousarray(cur).view(np.uint32)[..., 0][::step, ::step]
    return a != b


def components(mask: np.ndarray, step: int = 4, join: int = 2) -> list[Rect]:
    """Boxes (frame pixels) of the separate changed areas; cells within ``join`` cells are one area."""
    h, w = mask.shape
    seen = np.zeros_like(mask)
    boxes = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        stack, ys, xs = [(y0, x0)], [], []
        while stack:
            y, x = stack.pop()
            ys.append(y)
            xs.append(x)
            sub = mask[max(0, y - join):y + join + 1, max(0, x - join):x + join + 1]
            for dy, dx in zip(*np.nonzero(sub)):
                yy, xx = max(0, y - join) + dy, max(0, x - join) + dx
                if not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        boxes.append((int(min(xs)) * step, int(min(ys)) * step, int(min((max(xs) + 1) * step, w * step)),
                      int(min((max(ys) + 1) * step, h * step))))
    return boxes


def union(boxes: list[Rect]) -> Rect:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


@dataclass(frozen=True)
class Answer:
    x: float  # full-frame pixels, continuous
    y: float
    confidence: float


def locate_in(engine, pixels: np.ndarray, rect: Rect, instruction: str):
    """Ask the engine on ``pixels[rect]``; return the answer in full-frame pixels and in crop pixels."""
    x0, y0, x1, y1 = rect
    pt = engine.locate(pixels[y0:y1, x0:x1], instruction)
    return Answer(pt.x + x0, pt.y + y0, float(pt.confidence)), pt


@dataclass
class CropPolicy:
    mode: str = "union"  # full | union | components
    margin: int = 32
    min_side: int = 224
    multiple: int = 28
    max_share: float = 0.5  # changed box over this share of the frame area -> full frame
    min_confidence: float = 0.0  # crop answer below this -> full frame
    border: int = 8  # crop answer within this many pixels of a crop edge that is not the frame edge -> full frame
    step: int = 4
    max_components: int = 4
    stats: dict = field(default_factory=dict)

    def decide(self, engine, pixels: np.ndarray, ref: np.ndarray | None, instruction: str) -> tuple[Answer, dict]:
        h, w = pixels.shape[:2]
        info: dict = {"mode": self.mode, "passes": []}

        def full(path: str):
            t = time.perf_counter()
            a, _ = locate_in(engine, pixels, (0, 0, w, h), instruction)
            info["passes"].append({"rect": [0, 0, w, h], "ms": (time.perf_counter() - t) * 1e3, "conf": a.confidence})
            info["path"] = path
            return a, info

        if self.mode == "full":
            return full("full")
        if ref is None or ref.shape != pixels.shape:
            return full("full_no_reference")
        boxes = components(changed_mask(ref, pixels, self.step), self.step)
        if not boxes:
            return full("full_no_change")
        u = union(boxes)
        info["changed"] = list(u)
        info["components"] = len(boxes)
        if self.mode == "union" or len(boxes) > self.max_components:
            targets = [u]
        else:
            targets = boxes
        area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in targets)
        if area > self.max_share * w * h:
            return full("full_large_change")
        best = None
        for b in targets:
            rect = plan_crop(b, w, h, self.margin, self.min_side, self.multiple)
            t = time.perf_counter()
            a, local = locate_in(engine, pixels, rect, instruction)
            cw, ch = rect[2] - rect[0], rect[3] - rect[1]
            # A crop edge that is also the frame edge is not a reason to doubt the answer.
            lx, ly = local.x, local.y
            edge = ((lx < self.border and rect[0] > 0) or (ly < self.border and rect[1] > 0)
                    or (lx > cw - self.border and rect[2] < w) or (ly > ch - self.border and rect[3] < h))
            info["passes"].append({"rect": list(rect), "ms": (time.perf_counter() - t) * 1e3,
                                   "conf": a.confidence, "border": edge})
            if best is None or a.confidence > best[0].confidence:
                best = (a, edge)
        a, edge = best
        if edge:
            return full("full_after_border")
        if a.confidence < self.min_confidence:
            return full("full_after_low_confidence")
        info["path"] = "crop"
        return a, info
