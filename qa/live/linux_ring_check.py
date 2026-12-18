"""Manual check on Linux (X11): openSkydive's edge ring takes no click, the screen stream may lie under it, and the bar
is no taller than what it shows.

Run it while the ring shows (a task is running, or the app's demo mode, OPENSKYDIVE_FAKE=1), on the desktop the
app is on: python3 qa/live/linux_ring_check.py. Standard library only; it loads libX11, libXext and libXtst.

For every window titled "openSkydive ring" (and "openSkydive ink" when it is up) it reads, from the X server:
- the input shape of the window and of its top-level window (the window manager's frame, or itself): it must be
  empty, 0 rectangles. tao's own click-through leaves 1 by 1 px; the screen stream helper (--own-pid) lets a
  strip lie over the window it streams only when its top level's input shape is empty;
- its size: a strip's thinner side must be at most THIN_MOST px (the helper's limit);
- where the pointer lands at the middle of each strip: the X server must put it in a window that is not the
  strip's. This moves the pointer (XTest) and puts it back after; --no-pointer leaves it alone.
There must be four strips, all mapped. The bar (the window titled "openSkydive"), when it is mapped, must be less than
BAR_BELOW px tall: while a task acts it shows a 48 px pill, and GTK keeps a window that is not resizable at least
200 px tall, whose clear part then lies over the window being worked on (run it while the pill shows, not while a
question is open). It prints one line per check and exits 0 when all pass, 1 when one fails,
2 when there is no ring (or no X display).

libXext gives a count of 0 for an input shape it could not allocate as well as for an empty one; this check runs
on a desktop with memory to spare, and the pointer check covers the same ground.
"""
import argparse
import ctypes
import ctypes.util
import sys
import time

TITLES = ("openSkydive ring", "openSkydive ink")
STRIPS = 4
THIN_MOST = 32  # px, as THIN_MOST in bridge/native/screen-stream-linux/screen_stream.c
SHAPE_INPUT = 2  # ShapeInput
BAR = "openSkydive"
BAR_BELOW = 150  # px: under GTK's 200 px floor for a window that is not resizable, over the pill at a scale of 2


def verdict(windows: list[dict]) -> list[tuple[bool, str]]:
    """The checks, from what was read: one dict per window found, with ``title``, ``viewable``, ``width``,
    ``height``, ``rects`` and ``top_rects`` (input-shape rectangles; None: not read), and ``pointer_in`` (True when
    the pointer at its middle landed in it; None: not tried)."""
    strips = [w for w in windows if w["title"] == TITLES[0]]
    out = [(len(strips) == STRIPS and all(w["viewable"] for w in strips),
            f"{len(strips)} ring strips, {sum(w['viewable'] for w in strips)} mapped (want {STRIPS}, all mapped)")]
    for w in windows:
        if not w["viewable"]:
            continue
        if w["title"] == BAR:
            out.append((w["height"] < BAR_BELOW, f"bar {w['width']}x{w['height']}: {w['height']} px tall "
                        f"(want less than {BAR_BELOW})"))
            continue
        name = f"{w['title']} {w['width']}x{w['height']}"
        out.append((w["rects"] == 0 and w["top_rects"] == 0,
                    f"{name}: input shape {w['rects']} rectangles, its top level's {w['top_rects']} (want 0, 0)"))
        if w["title"] == TITLES[0]:
            out.append((min(w["width"], w["height"]) <= THIN_MOST,
                        f"{name}: thinner side {min(w['width'], w['height'])} px (want at most {THIN_MOST})"))
            if w["pointer_in"] is not None:
                out.append((not w["pointer_in"], f"{name}: the pointer at its middle "
                            + ("lands in it (it takes clicks)" if w["pointer_in"] else "goes through")))
    return out


class X:
    def __init__(self):
        self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.ext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")
        self.tst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        x, ul, vp = self.x, ctypes.c_ulong, ctypes.c_void_p
        x.XOpenDisplay.restype = vp
        x.XDefaultRootWindow.argtypes, x.XDefaultRootWindow.restype = [vp], ul
        x.XQueryTree.argtypes = [vp, ul, ctypes.POINTER(ul), ctypes.POINTER(ul), ctypes.POINTER(ctypes.POINTER(ul)),
                                 ctypes.POINTER(ctypes.c_uint)]
        x.XFetchName.argtypes = [vp, ul, ctypes.POINTER(ctypes.c_char_p)]
        x.XFree.argtypes = [vp]
        x.XQueryPointer.argtypes = [vp, ul, ctypes.POINTER(ul), ctypes.POINTER(ul)] + \
            [ctypes.POINTER(ctypes.c_int)] * 4 + [ctypes.POINTER(ctypes.c_uint)]
        x.XTranslateCoordinates.argtypes = [vp, ul, ul, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                                            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ul)]
        x.XSync.argtypes = [vp, ctypes.c_int]
        self.ext.XShapeGetRectangles.restype = vp
        self.ext.XShapeGetRectangles.argtypes = [vp, ul, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                                                 ctypes.POINTER(ctypes.c_int)]
        self.tst.XTestFakeMotionEvent.argtypes = [vp, ctypes.c_int, ctypes.c_int, ctypes.c_int, ul]
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise OSError("no X display (DISPLAY)")
        self.root = x.XDefaultRootWindow(self.d)

    def tree(self, w):
        """(parent, children bottom to top)"""
        r, p, ch, n = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        if not self.x.XQueryTree(self.d, w, ctypes.byref(r), ctypes.byref(p), ctypes.byref(ch), ctypes.byref(n)):
            return None, []
        kids = [ch[i] for i in range(n.value)]
        if ch:
            self.x.XFree(ch)
        return p.value, kids

    def name(self, w):
        out = ctypes.c_char_p()
        if self.x.XFetchName(self.d, w, ctypes.byref(out)) and out.value is not None:
            return out.value.decode("utf-8", "replace")
        return None

    def attrs(self, w):
        """(viewable, width, height, root x, root y)"""
        class Attrs(ctypes.Structure):
            _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                        ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                        ("root", ctypes.c_ulong), ("class", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                        ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int),
                        ("backing_planes", ctypes.c_ulong), ("backing_pixel", ctypes.c_ulong),
                        ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                        ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int),
                        ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
                        ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int),
                        ("screen", ctypes.c_void_p)]
        a = Attrs()
        self.x.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Attrs)]
        self.x.XGetWindowAttributes(self.d, w, ctypes.byref(a))
        rx, ry, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
        self.x.XTranslateCoordinates(self.d, w, self.root, 0, 0, ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(child))
        return a.map_state == 2, a.width, a.height, rx.value, ry.value  # IsViewable

    def input_rects(self, w):
        count, order = ctypes.c_int(-1), ctypes.c_int()
        rects = self.ext.XShapeGetRectangles(self.d, w, SHAPE_INPUT, ctypes.byref(count), ctypes.byref(order))
        if rects:
            self.x.XFree(rects)
        return count.value if count.value >= 0 else None

    def top_level(self, w):
        while True:
            parent, _ = self.tree(w)
            if parent in (None, 0, self.root):
                return w
            w = parent

    def subtree(self, w):
        seen, todo = set(), [w]
        while todo:
            c = todo.pop()
            seen.add(c)
            todo += self.tree(c)[1]
        return seen

    def pointer(self):
        """(child of root under the pointer, root x, root y)"""
        r, c = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy, m = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint()
        self.x.XQueryPointer(self.d, self.root, ctypes.byref(r), ctypes.byref(c), ctypes.byref(rx), ctypes.byref(ry),
                             ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(m))
        return c.value, rx.value, ry.value

    def move(self, px, py):
        self.tst.XTestFakeMotionEvent(self.d, -1, px, py, 0)
        self.x.XSync(self.d, 0)


def read(x: X, pointer: bool) -> list[dict]:
    found, todo = [], [x.root]
    while todo:
        w = todo.pop()
        kids = x.tree(w)[1]
        todo += kids
        title = x.name(w) if w != x.root else None
        if title in TITLES or title == BAR:
            viewable, width, height, rx, ry = x.attrs(w)
            shapes = (x.input_rects(w), x.input_rects(x.top_level(w))) if title in TITLES else (None, None)
            found.append(dict(id=w, title=title, viewable=viewable, width=width, height=height, rx=rx, ry=ry,
                              rects=shapes[0], top_rects=shapes[1], pointer_in=None))
    if pointer:
        _, back_x, back_y = x.pointer()
        try:
            for w in found:
                if w["title"] == TITLES[0] and w["viewable"]:
                    x.move(w["rx"] + w["width"] // 2, w["ry"] + w["height"] // 2)
                    time.sleep(0.2)
                    under = x.pointer()[0]
                    w["pointer_in"] = bool(under) and w["id"] in x.subtree(under)
        finally:
            x.move(back_x, back_y)
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-pointer", action="store_true", help="do not move the pointer onto the strips")
    a = ap.parse_args()
    try:
        x = X()
    except OSError as error:
        print(f"FAIL  {error}")
        return 2
    windows = read(x, not a.no_pointer)
    if not any(w["title"] == TITLES[0] for w in windows):
        print("FAIL  no window titled 'openSkydive ring': show the ring first (a running task, or OPENSKYDIVE_FAKE=1)")
        return 2
    results = verdict(windows)
    for ok, line in results:
        print(("PASS  " if ok else "FAIL  ") + line)
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
