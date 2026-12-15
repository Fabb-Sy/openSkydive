"""TEST ONLY: a stand-in click engine with scripted answers, and a fake screen and page.

Nothing here is a model. ``ScriptedEngine`` answers whatever its script says, so the loop can be
tested without weights or a GPU. It lives under ``tests/`` and is not importable from the
``openskydive`` package, so ``openskydive run`` cannot select it; it is also marked
``test_only`` and the run command refuses any engine carrying that mark.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
import time

import numpy as np

from openskydive.streams import Frame, now_ns


@dataclass(frozen=True)
class Point:  # same fields as openskydive.engines.Point
    x: float
    y: float
    confidence: float


class ScriptedEngine:
    test_only = True
    name = "test-scripted"

    def __init__(self, answer, delay_s: float = 0.0, block: threading.Event | None = None):
        """``answer(pixels) -> (x, y, confidence)`` in continuous frame pixels."""
        self.answer, self.delay_s, self.block = answer, delay_s, block
        self.calls = 0

    def locate(self, pixels, instruction):
        self.calls += 1
        if self.block is not None:
            self.block.wait(5)
        if self.delay_s:
            time.sleep(self.delay_s)
        x, y, c = self.answer(pixels)
        return Point(x, y, c)


class FakeScreen:
    """A stream that, like ScreenCaptureKit, delivers a frame only when the content changes."""

    def __init__(self, w=64, h=64, region=(100.0, 100.0, 64.0, 64.0), scale=(1.0, 1.0)):
        self.region, self.scale = region, scale
        self.pixels = np.zeros((h, w, 4), np.uint8)
        self.seq = 0
        self._frame = None
        self._cond = threading.Condition()

    def show(self, pixels=None, latency_s=0.0):
        """Publish the current pixels (optionally after a capture latency)."""
        snap = (self.pixels if pixels is None else pixels).copy()
        if latency_s:
            time.sleep(latency_s)
        with self._cond:
            self.seq += 1
            t = now_ns()
            self._frame = Frame(snap, self.seq, t, t, t, t, t, self.region, self.scale, 0)
            self._cond.notify_all()

    def latest(self, copy=True):
        with self._cond:
            return self._frame

    def wait_newer(self, seq, timeout=None, copy=True):
        with self._cond:
            self._cond.wait_for(lambda: self.seq > seq, timeout)
            return self._frame if self.seq > seq else None


class FakePage:
    """A 4x4 grid on a FakeScreen; a click on the lit cell lights another one.

    Acts as the executor's driver: ``click`` blocks ``click_s`` and puts the mouse-down
    ``down_s`` into it; a hit redraws ``redraw_s`` after the mouse-down.
    """

    def __init__(self, screen: FakeScreen, grid=4, click_s=0.08, down_s=0.03, redraw_s=0.02, seed=1):
        self.screen, self.grid = screen, grid
        self.click_s, self.down_s, self.redraw_s = click_s, down_s, redraw_s
        self.rng = np.random.default_rng(seed)
        self.target = 0
        self.hits = self.misses = 0
        self.log: list[tuple[str, int, int]] = []  # (hit|miss, clicked cell, target)
        self._draw()

    def cell_px(self):
        return self.screen.pixels.shape[1] // self.grid

    def _draw(self):
        c = self.cell_px()
        self.screen.pixels[:] = 0
        tx, ty = self.target % self.grid, self.target // self.grid
        self.screen.pixels[ty * c:(ty + 1) * c, tx * c:(tx + 1) * c] = 255
        self.screen.show()

    def click(self, x, y):
        time.sleep(self.down_s)
        rx, ry = self.screen.region[:2]
        c = self.cell_px() / self.screen.scale[0]
        cell = int((y - ry) // c) * self.grid + int((x - rx) // c)
        if cell == self.target:
            self.hits += 1
            self.log.append(("hit", cell, self.target))
            nxt = int(self.rng.integers(self.grid * self.grid - 1))
            self.target = nxt + (nxt >= self.target)
            threading.Timer(self.redraw_s, self._draw).start()
        else:
            self.misses += 1
            self.log.append(("miss", cell, self.target))
        time.sleep(max(0.0, self.click_s - self.down_s))


def brightest_cell_centre(pixels, conf=0.9):
    """The scripted answer for the fake page: centre of the lit pixels (tests only)."""
    m = pixels[..., 0] > 128
    if not m.any():
        return (0.5, 0.5, 0.0)
    ys, xs = np.nonzero(m)
    return ((xs.min() + xs.max() + 1) / 2, (ys.min() + ys.max() + 1) / 2, conf)
