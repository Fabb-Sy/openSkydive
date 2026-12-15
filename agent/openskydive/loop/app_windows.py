"""Which window of the scoped app a task is about, when the app has several.

The scope used to be "the app's front window". With several windows (or several processes of the
same app, such as a second Chrome with its own profile) the task's window may be behind another
one, and the planner then sees the wrong page. Before the first observation the run now:

1. lists the app's normal on-screen windows across all its processes (:func:`list_app_windows`:
   window number, process, bounds, title, front to back), reading titles of that app only (from
   the window server, or from Accessibility when the process has no Screen Recording permission);
2. picks one: the only window; else the one window whose title shares a word with the task
   (:func:`match_by_words`, no planner call); else asks the planner with the task and the titles
   alone, no screenshot and no tree (:class:`WindowChooser`), which may also ask the user;
3. brings it to the front (:func:`raise_window`), so the scope, the window guard, the stream crop
   and the tree read (the process's front window) all follow it. ``Scope.window`` then pins the
   window by number: the guard requires that very window in front and on top at each point.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from .windows import on_screen_windows, window_titles

MIN_SIZE = 50.0


@dataclass(frozen=True)
class AppWindow:
    pid: int
    number: int  # CoreGraphics window number
    bounds: tuple[float, float, float, float]
    title: str
    front: bool  # the app's frontmost window

    def label(self) -> str:
        return self.title or "(untitled)"


def app_titles(pids) -> dict[int, str]:
    """Window titles of these processes by window number: from the window server where it gives them
    (needs Screen Recording), else from Accessibility, matched to the windows by position and size."""
    cg = window_titles(pids)
    if cg and all(cg.values()):
        return cg
    out = dict(cg)
    ws = [w for w in on_screen_windows() if w.pid in set(pids)]
    for pid in set(pids):
        out.update({n: t for n, t in match_titles([w for w in ws if w.pid == pid], _ax_windows(pid)).items()
                    if not out.get(n)})
    return out


def match_titles(windows, ax: list[tuple[str, tuple[float, float, float, float]]], tol: float = 2.0) -> dict[int, str]:
    """Window number -> title, pairing each window with an Accessibility window of the same bounds,
    one to one. Windows stacked at the same bounds (a browser opens new windows on top of the last
    one) pair in order: both lists run front to back."""
    out, used = {}, set()
    for w in windows:
        for i, (title, b) in enumerate(ax):
            if i not in used and all(abs(p - q) <= tol for p, q in zip(w.bounds, b)):
                out[w.number] = title
                used.add(i)
                break
    return out


def list_app_windows(name: str, app_name_of: Callable[[int], str], windows=on_screen_windows,
                     titles=app_titles) -> list[AppWindow]:
    """Normal on-screen windows of every process named ``name``, front to back."""
    ws = [w for w in windows() if w.layer == 0 and w.bounds[2] > MIN_SIZE and w.bounds[3] > MIN_SIZE]
    names: dict[int, str] = {}
    mine = [w for w in ws if names.setdefault(w.pid, app_name_of(w.pid)) == name]
    t = titles({w.pid for w in mine}) if mine else {}
    return [AppWindow(w.pid, w.number, tuple(w.bounds), t.get(w.number, ""), i == 0) for i, w in enumerate(mine)]


_STOP = {"the", "and", "for", "with", "into", "then", "that", "this", "from", "window", "page", "tab", "app",
         "type", "pick", "click", "press", "open", "submit", "light", "name", "new"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]{3,}", text.lower()) if w not in _STOP}


def match_by_words(task: str, wins: list[AppWindow], app_name: str = "") -> AppWindow | None:
    """The one window whose title shares a word with the task (words of the app's own name and
    common task verbs do not count), or None when none or several do."""
    tw = _words(task) - _words(app_name)
    hits = [w for w in wins if _words(w.title) & tw]
    return hits[0] if len(hits) == 1 else None


CHOOSE_TOOL = {
    "name": "choose_window",
    "description": "Choose the window of the app the task is about, or ask the user if the titles do not tell.",
    "input_schema": {
        "type": "object",
        "properties": {
            "window": {"type": "integer", "description": "The number of the window in the list; 0 to ask."},
            "question": {"type": "string", "description": "When window is 0: the question for the user; else empty."},
        },
        "required": ["window", "question"],
        "additionalProperties": False,
    },
}

CHOOSE_PROMPT = ("You choose which window of an app a computer task is about, from the window titles alone. "
                 "Call choose_window once. Pick the window whose title fits the task best: a page, form or "
                 "document the task speaks of is usually in a window whose title names it, its site or its kind. "
                 "If no title fits better than the others, set window to 0 and ask the user which one.")


@dataclass
class Choice:
    window: AppWindow | None
    how: str  # only | words | planner | ask
    question: str = ""
    latency_ms: float = 0.0
    calls: int = 0
    usage: dict = field(default_factory=dict)


class WindowChooser:
    """One planner call with the task and the window titles, nothing else, to pick a window."""

    def __init__(self, model):
        self.model = model

    def __call__(self, task: str, app: str, wins: list[AppWindow]) -> Choice:
        lines = "\n".join(f"{i}. {w.label()}" + (" (in front)" if w.front else "") for i, w in enumerate(wins, 1))
        messages = [{"role": "user", "content": [{"type": "text", "text": f"Task: {task}\n\nWindows of {app}:\n{lines}"}]}]
        reply = self.model([{"type": "text", "text": CHOOSE_PROMPT}], [CHOOSE_TOOL], messages)
        calls = [c for c in reply.tool_calls if c[1] == "choose_window"]
        n = calls[0][2].get("window") if calls else None
        base = dict(latency_ms=reply.latency_ms, calls=1, usage=dict(reply.usage or {}))
        if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(wins):
            return Choice(wins[n - 1], "planner", **base)
        q = (calls[0][2].get("question") if calls else "") or f"Which {app} window is the task about?"
        return Choice(None, "ask", question=q, **base)


def choose_window(task: str, app: str, wins: list[AppWindow], chooser: Callable | None) -> Choice:
    if len(wins) == 1:
        return Choice(wins[0], "only")
    w = match_by_words(task, wins, app)
    if w is not None:
        return Choice(w, "words")
    if chooser is None:
        return Choice(None, "ask", question=f"Which {app} window is the task about: "
                      + "; ".join(x.label() for x in wins) + "?")
    return chooser(task, app, wins)


# ---- bring a window to the front ---------------------------------------------------------------

def _front_number(windows) -> int | None:
    f = next((x for x in windows() if x.layer == 0 and x.bounds[2] > MIN_SIZE and x.bounds[3] > MIN_SIZE), None)
    return f.number if f else None


def raise_window(w: AppWindow, timeout: float = 2.0, windows=on_screen_windows,
                 raiser: Callable[[int, str], str | None] | None = None) -> str | None:
    """Bring window ``w`` to the front. Returns what went wrong, or None once the window server
    shows it as the frontmost normal window."""
    if _front_number(windows) == w.number:
        return None
    err = (raiser or _ax_raise)(w.pid, w.title)
    if err:
        return err
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if _front_number(windows) == w.number:
            return None
        time.sleep(0.05)
    return f"window {w.label()!r} did not come to the front"


class _AX:
    """Accessibility through ctypes (the process needs Accessibility permission)."""

    def __init__(self):
        vp = ctypes.c_void_p
        self.vp = vp
        ax = self.ax = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
        cf = self.cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        ax.AXIsProcessTrusted.restype = ctypes.c_bool
        ax.AXUIElementCreateApplication.restype = vp
        ax.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
        ax.AXUIElementCopyAttributeValue.argtypes = [vp, vp, ctypes.POINTER(vp)]
        ax.AXUIElementPerformAction.argtypes = [vp, vp]
        ax.AXUIElementSetAttributeValue.argtypes = [vp, vp, vp]
        ax.AXValueGetValue.restype = ctypes.c_bool
        ax.AXValueGetValue.argtypes = [vp, ctypes.c_int, vp]
        cf.CFStringCreateWithCString.restype = vp
        cf.CFStringCreateWithCString.argtypes = [vp, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [vp]
        cf.CFArrayGetValueAtIndex.restype = vp
        cf.CFArrayGetValueAtIndex.argtypes = [vp, ctypes.c_long]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [vp, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]

    def s(self, x: str):
        return self.cf.CFStringCreateWithCString(None, x.encode(), 0x08000100)

    def attr(self, el, name: str):
        v = self.vp()
        return v if self.ax.AXUIElementCopyAttributeValue(el, self.s(name), ctypes.byref(v)) == 0 and v.value else None

    def string(self, v) -> str:
        buf = ctypes.create_string_buffer(1024)
        return buf.value.decode("utf-8", "replace") if v and self.cf.CFStringGetCString(v, buf, len(buf), 0x08000100) else ""

    def windows(self, pid: int):
        app = self.ax.AXUIElementCreateApplication(pid)
        arr = self.attr(app, "AXWindows")
        return app, ([self.cf.CFArrayGetValueAtIndex(arr, i) for i in range(self.cf.CFArrayGetCount(arr))] if arr else [])

    def bounds(self, win) -> tuple[float, float, float, float] | None:
        pt, sz = (ctypes.c_double * 2)(), (ctypes.c_double * 2)()
        p, z = self.attr(win, "AXPosition"), self.attr(win, "AXSize")
        # kAXValueCGPointType 1, kAXValueCGSizeType 2: two doubles each
        if not (p and z and self.ax.AXValueGetValue(p, 1, ctypes.cast(pt, self.vp))
                and self.ax.AXValueGetValue(z, 2, ctypes.cast(sz, self.vp))):
            return None
        return (pt[0], pt[1], sz[0], sz[1])


def _ax_windows(pid: int) -> list[tuple[str, tuple[float, float, float, float]]]:
    """(title, bounds) of the process's Accessibility windows; [] without permission."""
    try:
        a = _AX()
        if not a.ax.AXIsProcessTrusted():
            return []
        out = []
        for win in a.windows(pid)[1]:
            b = a.bounds(win)
            if b is not None:
                out.append((a.string(a.attr(win, "AXTitle")), b))
        return out
    except Exception:  # noqa: BLE001 - no titles rather than no run
        return []


def _ax_raise(pid: int, title: str) -> str | None:
    """Accessibility: raise the window titled ``title`` of ``pid`` and make its process frontmost."""
    a = _AX()
    if not a.ax.AXIsProcessTrusted():
        return "this process has no Accessibility permission to bring a window to the front"
    app, wins = a.windows(pid)
    if not wins:
        return f"no Accessibility windows for pid {pid}"
    true = a.vp.in_dll(a.cf, "kCFBooleanTrue")
    for win in wins:
        if a.string(a.attr(win, "AXTitle")) == title:
            a.ax.AXUIElementPerformAction(win, a.s("AXRaise"))
            a.ax.AXUIElementSetAttributeValue(win, a.s("AXMain"), true)
            a.ax.AXUIElementSetAttributeValue(app, a.s("AXFrontmost"), true)
            return None
    return f"no window titled {title!r} in pid {pid}"
