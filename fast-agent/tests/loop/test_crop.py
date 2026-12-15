"""Crop planning, change areas and the answer's way back to full-frame pixels."""

from __future__ import annotations

import numpy as np
import pytest

from openskydive.loop.crop import CropPolicy, changed_mask, components, locate_in, plan_crop, union

from .standin import Point

W = H = 1280


class Probe:
    """Test engine: answers the position of the one marked pixel in what it is given (or a fixed one)."""

    def __init__(self, conf=0.9, fixed=None):
        self.conf, self.fixed, self.shapes = conf, fixed, []

    def locate(self, pixels, instruction):
        self.shapes.append(pixels.shape[:2])
        if self.fixed is not None:
            return Point(*self.fixed(pixels), self.conf)
        ys, xs = np.nonzero(pixels[..., 1] == 200)
        if not len(xs):
            return Point(0.0, 0.0, 0.01)
        return Point(xs[0] + 0.5, ys[0] + 0.5, self.conf)


def frame(*marks, w=W, h=H):
    f = np.zeros((h, w, 4), np.uint8)
    for x, y in marks:
        f[y, x, 1] = 200
    return f


@pytest.mark.parametrize("bbox", [(600, 600, 680, 680), (0, 0, 80, 80), (1200, 1200, 1280, 1280),
                                  (0, 1240, 40, 1280), (1270, 0, 1280, 10)])
def test_plan_crop_size_snap_and_clamp(bbox):
    x0, y0, x1, y1 = plan_crop(bbox, W, H, margin=32, min_side=224, multiple=28)
    assert 0 <= x0 < x1 <= W and 0 <= y0 < y1 <= H
    assert (x1 - x0) % 28 == 0 and (y1 - y0) % 28 == 0
    assert x1 - x0 >= 224 and y1 - y0 >= 224
    assert x0 <= bbox[0] and y0 <= bbox[1] and x1 >= bbox[2] and y1 >= bbox[3]


def test_plan_crop_frame_smaller_than_minimum_takes_whole_axis():
    assert plan_crop((10, 10, 20, 20), 100, 300, min_side=224) == (0, 0, 100, 224)


@pytest.mark.parametrize("pt", [(0, 0), (1279, 1279), (0, 1279), (1279, 0), (640, 3), (37, 911)])
def test_round_trip_to_full_frame_pixels(pt):
    f = frame(pt)
    rect = plan_crop((pt[0], pt[1], pt[0] + 1, pt[1] + 1), W, H)
    a, local = locate_in(Probe(), f, rect, "x")
    assert (a.x, a.y) == (pt[0] + 0.5, pt[1] + 0.5)
    assert (local.x + rect[0], local.y + rect[1]) == (a.x, a.y)


def test_components_and_union():
    ref = np.zeros((H, W, 4), np.uint8)
    cur = ref.copy()
    cur[80:160, 80:160] = 50  # one area going dark/bright
    cur[960:1040, 1120:1200] = 90  # another, far away
    boxes = sorted(components(changed_mask(ref, cur)))
    assert boxes == [(80, 80, 160, 160), (1120, 960, 1200, 1040)]
    assert union(boxes) == (80, 80, 1200, 1040)


def test_union_crop_answer_maps_back():
    ref = frame()
    cur = frame((700, 300))
    cur[290:310, 690:710, 0] = 9  # the visible change around the mark
    eng = Probe()
    a, info = CropPolicy("union").decide(eng, cur, ref, "x")
    assert info["path"] == "crop" and (a.x, a.y) == (700.5, 300.5)
    assert eng.shapes[0][0] < H and eng.shapes[0][1] < W


def test_components_best_confidence_wins():
    ref = frame()
    cur = frame((1100, 1000))
    cur[100:140, 100:140, 2] = 30  # a change elsewhere with nothing the probe looks for
    cur[990:1010, 1090:1110, 0] = 9
    a, info = CropPolicy("components").decide(Probe(), cur, ref, "x")
    assert len(info["passes"]) == 2 and info["path"] == "crop"
    assert (a.x, a.y) == (1100.5, 1000.5)


def test_fallbacks():
    cur = frame((10, 10))
    # No reference frame, and no change: full frame.
    assert CropPolicy().decide(Probe(), cur, None, "x")[1]["path"] == "full_no_reference"
    assert CropPolicy().decide(Probe(), cur, cur.copy(), "x")[1]["path"] == "full_no_change"
    # Most of the frame changed.
    big = cur.copy()
    big[:1000, :1000, 2] = 1
    assert CropPolicy().decide(Probe(), big, cur, "x")[1]["path"] == "full_large_change"
    # Low confidence on the crop.
    ref = frame()
    cur = frame((700, 300))
    assert CropPolicy(min_confidence=0.95).decide(Probe(conf=0.5), cur, ref, "x")[1]["path"] == "full_after_low_confidence"
    # Answer on an inner crop border: retried on the whole frame.
    a, info = CropPolicy().decide(Probe(fixed=lambda p: (1.0, 50.0)), cur, ref, "x")
    assert info["path"] == "full_after_border" and len(info["passes"]) == 2
