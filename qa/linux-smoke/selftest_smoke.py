"""Offline self-test of smoke.py's placement and click-through checks, on a made-up X server. No display needed:
  bridge/.venv/bin/python qa/linux-smoke/selftest_smoke.py
"""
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
    """The pointer lands in whatever `under(x, y)` says: a window id, or 0 for none."""

    def __init__(self, under):
        self.under, self.at = under, (0, 0)
        self.root = 1

    def pointer(self):
        return self.under(*self.at), *self.at

    def move(self, px, py):
        self.at = (px, py)


def strip(x, y, w, h):
    return {"title": smoke.ring.TITLES[0], "viewable": True, "rx": x, "ry": y, "width": w, "height": h}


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
    fake = FakeX(lambda x, y: xterm)
    fake.at = (5, 5)
    smoke.under_points(fake, smoke.middles(W, H))
    check("the pointer is put back", fake.at == (5, 5))
    print(("FAIL  " if failures else "PASS  ") + f"{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
