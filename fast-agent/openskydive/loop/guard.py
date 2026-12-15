"""Window guard: clicks go out only while the expected window is on top where they land.

The executor's allowed region is coordinates only. If another window covers the region, or the
benchmark's app is not frontmost (a background browser swallows the click), a click inside the
region lands somewhere else. The guard checks, from the window server's own list:

* the topmost window (any layer) at the point belongs to the expected process, and
* the frontmost normal window on screen belongs to it too (its app is the active one).

It runs synchronously before every click (:class:`GuardedDriver`, about 1 ms) and in a watcher
thread every ``interval_s`` over the whole region, stopping the executor on the first failure.
"""

from __future__ import annotations

import threading
from typing import Callable

from .windows import Window, on_screen_windows, topmost_at


class WindowGuardError(RuntimeError):
    pass


class WindowGuard:
    def __init__(self, pid: int, region: tuple[float, float, float, float],
                 windows: Callable[[], list[Window]] = on_screen_windows, ignore_pids: tuple[int, ...] = (),
                 window: int | None = None):
        self.pid = pid
        # The one window of the app the run was given (its number), when the app has several: it
        # must be the frontmost normal window, and no other normal window of the app may be on top
        # at a point (its own popups and menus, on higher layers, may).
        self.window = window
        self.region = region
        self.windows = windows
        # Processes whose windows are left out of both checks: the host's own overlay, which sits
        # above every app by design. Nothing else is let through.
        self.ignore_pids = frozenset(ignore_pids)
        self.checks = 0

    def probe_points(self) -> list[tuple[float, float]]:
        x, y, w, h = self.region
        m = 2.0
        return [(x + w / 2, y + h / 2), (x + m, y + m), (x + w - m, y + m), (x + m, y + h - m), (x + w - m, y + h - m)]

    def check(self, points: list[tuple[float, float]] | None = None) -> str | None:
        """None if every point is safe to click, else what is wrong."""
        self.checks += 1
        ws = [w for w in self.windows() if w.pid not in self.ignore_pids]
        front = next((w for w in ws if w.layer == 0 and w.bounds[2] > 1 and w.bounds[3] > 1), None)
        if front is None or front.pid != self.pid:
            return f"frontmost window is {front} (expected pid {self.pid})"
        if self.window is not None and front.number != self.window:
            return f"frontmost window is {front} (expected window {self.window})"
        for x, y in points or self.probe_points():
            top = topmost_at(x, y, ws)
            if top is None or top.pid != self.pid:
                return f"topmost window at ({x:.0f}, {y:.0f}) is {top} (expected pid {self.pid})"
            if self.window is not None and top.layer == 0 and top.number != self.window:
                return f"topmost window at ({x:.0f}, {y:.0f}) is {top} (expected window {self.window})"
        return None


class GuardedDriver:
    """A driver whose every click is preceded by a guard check at that point."""

    def __init__(self, driver, guard: WindowGuard, on_violation: Callable[[str], None] | None = None):
        self.driver = driver
        self.guard = guard
        self.on_violation = on_violation
        self.refused = 0

    def click(self, x: float, y: float) -> None:
        bad = self.guard.check([(x, y)])
        if bad is not None:
            self.refused += 1
            if self.on_violation is not None:
                self.on_violation(bad)
            raise WindowGuardError(bad)
        self.driver.click(x, y)


class GuardWatch:
    """Check the whole region every ``interval_s``; call ``on_violation(detail)`` once and stop."""

    def __init__(self, guard: WindowGuard, on_violation: Callable[[str], None], interval_s: float = 0.05):
        self.guard = guard
        self.on_violation = on_violation
        self.interval_s = interval_s
        self.violation: str | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="window-guard", daemon=True)

    def start(self) -> "GuardWatch":
        self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            bad = self.guard.check()
            if bad is not None:
                self.violation = bad
                self.on_violation(bad)
                return

    def close(self) -> None:
        self._stop.set()
        self._thread.join(1)
