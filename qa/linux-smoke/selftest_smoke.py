"""Offline self-test of smoke.py's placement and click-through checks, on a made-up X server. No display needed:
  bridge/.venv/bin/python qa/linux-smoke/selftest_smoke.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import smoke  # noqa: E402

failures = []
W, H = 1920, 1080


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


class FakeX:
    """The pointer lands in whatever `under(x, y)` says: a window id, or 0 for none. With stuck=True a move does
    nothing, as when the fake motion is lost."""

    def __init__(self, under, stuck=False):
        self.under, self.at, self.stuck = under, (0, 0), stuck
        self.root = 1

    def pointer(self):
        return self.under(*self.at), *self.at

    def move(self, px, py):
        if not self.stuck:
            self.at = (px, py)


def strip(x, y, w, h):
    return {"title": smoke.ring.TITLES[0], "viewable": True, "rx": x, "ry": y, "width": w, "height": h}


class FakeRemote:
    """RemoteControl with no app behind it: begin() gives no answer for the first `silent` starts."""
    started = 0

    def __init__(self, open_link, accept_timeout):
        pass

    async def begin(self, goal, mode):
        from openskydive_bridge.remote_control import NoAnswer
        FakeRemote.started += 1
        if FakeRemote.started <= FakeRemote.silent:
            raise NoAnswer()
        return {"task": "t", "mode": mode, "phase": "working"}

    async def close(self):
        pass


def begin_results(silent):
    FakeRemote.started, FakeRemote.silent = 0, silent
    saved = smoke.RemoteControl, smoke.wait_for, smoke.subprocess.run
    smoke.RemoteControl, smoke.wait_for = FakeRemote, lambda what, seconds, every=0.25: [{"title": "bar"}]
    smoke.subprocess.run = lambda *a, **k: None
    try:
        results = []
        asyncio.run(smoke.begin(Path("mcp.json"), None, results))
        return results
    finally:
        smoke.RemoteControl, smoke.wait_for, smoke.subprocess.run = saved


def main():
    right = [strip(*r) for r in smoke.edges(W, H)]
    check("the strips where ring.rs puts them pass", all(ok for ok, _ in smoke.placed(right, W, H)))
    check("ring.rs's edges on 1920x1080", smoke.edges(W, H) == [(0, 0, 1920, 6), (0, 1074, 1920, 6), (0, 6, 6, 1068),
                                                               (1914, 6, 6, 1068)])
    moved = right[:3] + [strip(1900, 6, 6, 1068)]
    check("a strip off its edge fails", not any(ok for ok, _ in smoke.placed(moved, W, H)))
    short = right[:2] + [strip(0, 6, 6, 500)] + right[3:]
    check("a strip short of its edge's length fails", not any(ok for ok, _ in smoke.placed(short, W, H)))
    check("three strips fail", not any(ok for ok, _ in smoke.placed(right[:3], W, H)))

    xterm = 0x400007
    check("the pointer landing in the window that was there passes",
          all(ok for ok, _ in smoke.through(FakeX(lambda x, y: xterm), [xterm] * 4, W, H)))
    check("the pointer landing in the strip fails",
          not all(ok for ok, _ in smoke.through(FakeX(lambda x, y: 0x600001 if y < 6 else xterm), [xterm] * 4, W, H)))
    check("no window there before the ring fails: landing nowhere is not going through",
          not any(ok for ok, _ in smoke.through(FakeX(lambda x, y: 0), [0] * 4, W, H)))
    check("no window under the pointer with the ring up fails",
          not all(ok for ok, _ in smoke.through(FakeX(lambda x, y: 0), [xterm] * 4, W, H)))
    stuck = FakeX(lambda x, y: xterm, stuck=True)
    stuck.at = (960, 540)
    before = smoke.under_points(stuck, smoke.middles(W, H))
    check("a pointer that never reaches the strips fails, though the same window is under it before and after",
          not any(ok for ok, _ in smoke.through(stuck, before, W, H)))
    late = FakeX(lambda x, y: xterm)
    before = smoke.under_points(late, smoke.middles(W, H))
    late.stuck = True
    check("a pointer that stops moving once the ring shows fails",
          not any(ok for ok, _ in smoke.through(late, before, W, H)))
    fake = FakeX(lambda x, y: xterm)
    fake.at = (5, 5)
    smoke.under_points(fake, smoke.middles(W, H))
    check("the pointer is put back", fake.at == (5, 5))
    check("a task begun on the idle app that is answered passes", all(ok for ok, _ in begin_results(0)))
    check("a task begun on the idle app with no answer fails, even when it begins once the bar is called up",
          not all(ok for ok, _ in begin_results(1)))
    print(("FAIL  " if failures else "PASS  ") + f"{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
