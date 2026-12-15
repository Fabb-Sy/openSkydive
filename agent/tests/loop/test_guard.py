from __future__ import annotations

import pytest

from openskydive.loop import GuardedDriver, WindowGuard, WindowGuardError
from openskydive.loop.windows import Window, on_screen_windows, topmost_at

REGION = (100.0, 100.0, 640.0, 640.0)
OURS = Window(pid=42, number=7, layer=0, bounds=(80.0, 40.0, 700.0, 800.0))


class Recorder:
    def __init__(self):
        self.clicks = []

    def click(self, x, y):
        self.clicks.append((x, y))


def guard(windows):
    return WindowGuard(42, REGION, windows=lambda: windows)


def test_ours_on_top_passes():
    assert guard([OURS]).check() is None


def test_other_window_over_part_of_region_fails():
    other = Window(pid=9, number=3, layer=0, bounds=(600.0, 600.0, 300.0, 300.0))
    # Another app's window is frontmost: refused even where it does not cover the point.
    assert "frontmost" in guard([other, OURS]).check([(150.0, 150.0)])
    # A floating panel (higher layer) of another app over the region.
    panel = Window(pid=9, number=4, layer=3, bounds=(690.0, 690.0, 100.0, 100.0))
    g = guard([panel, OURS])
    assert g.check([(150.0, 150.0)]) is None
    assert "topmost window at (700, 700)" in g.check([(700.0, 700.0)])
    assert g.check() is not None  # the region's centre and corners are probed when no point is given


def test_our_window_not_covering_region_fails():
    small = Window(pid=42, number=7, layer=0, bounds=(80.0, 40.0, 300.0, 300.0))
    assert guard([small]).check() is not None


def test_guarded_driver_refuses_and_reports():
    seen = []
    other = Window(pid=9, number=3, layer=0, bounds=(0.0, 0.0, 2000.0, 2000.0))
    wins = [OURS]
    drv = GuardedDriver(Recorder(), WindowGuard(42, REGION, windows=lambda: wins), on_violation=seen.append)
    drv.click(200, 200)
    wins.insert(0, other)
    with pytest.raises(WindowGuardError):
        drv.click(200, 200)
    assert drv.driver.clicks == [(200, 200)] and len(seen) == 1 and drv.refused == 1


def test_real_window_list_is_readable():
    ws = on_screen_windows()
    assert ws and all(w.pid > 0 for w in ws)
    w = next(w for w in ws if w.bounds[2] > 2 and w.bounds[3] > 2)
    top = topmost_at(w.bounds[0] + 1, w.bounds[1] + 1, ws)
    assert top is not None


def test_an_ignored_process_does_not_count_as_covering_and_nothing_else_is_let_through():
    overlay = Window(pid=77, number=5, layer=25, bounds=(0.0, 0.0, 2000.0, 60.0))  # a bar above everything
    panel = Window(pid=9, number=4, layer=3, bounds=(690.0, 690.0, 100.0, 100.0))
    assert "pid=77" in WindowGuard(42, (80.0, 40.0, 700.0, 800.0), windows=lambda: [overlay, OURS]).check()
    g = WindowGuard(42, (80.0, 40.0, 700.0, 800.0), windows=lambda: [overlay, panel, OURS], ignore_pids=(77,))
    assert g.check([(150.0, 50.0)]) is None
    assert "topmost window at (700, 700)" in g.check([(700.0, 700.0)])
