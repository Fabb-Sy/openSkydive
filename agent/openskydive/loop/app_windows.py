"""Which window of the scoped app a task is about, when the app has several.

The scope used to be "the app's front window". With several windows (or several processes of the
same app, such as a second Chrome with its own profile) the task's window may be behind another
one, and the planner then sees the wrong page. Before the first observation the run now:

1. lists the app's normal on-screen windows across all its processes (:func:`list_app_windows`:
   window number, process, bounds, title, front to back), reading titles of that app only (from
   the window server, or through the CUA driver when this process has no Screen Recording);
2. picks one: the only window; else the one window whose title shares a word with the task
   (:func:`match_by_words`, no planner call); else asks the planner with the task and the titles
   alone, no screenshot and no tree (:class:`WindowChooser`), which may also ask the user;
3. brings it to the front (:func:`raise_window`: activate its process; for another window of the
   same process, the app's window menu pressed through the driver. This process itself never
   calls Accessibility: the driver holds that grant), so the scope, the window guard, the stream crop
   and the tree read (the process's front window) all follow it. ``Scope.window`` then pins the
   window by number: the guard requires that very window in front and on top at each point.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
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


def app_titles(pids, computer=None, app_name: str = "") -> dict[int, str]:
    """Window titles of these processes by window number: from the window server where it gives them
    (needs Screen Recording), else read through the CUA driver (which holds Accessibility; this
    process needs no grant) and matched to the windows by position and size."""
    cg = window_titles(pids)
    if (cg and all(cg.values())) or computer is None:
        return cg
    out = dict(cg)
    ws = [w for w in on_screen_windows() if w.pid in set(pids) and w.layer == 0]
    for _ in range(2):  # a window still settling after it opened may not match its bounds yet
        for n, t in match_titles(ws, driver_windows(computer, app_name)).items():
            if not out.get(n):
                out[n] = t
        if all(out.get(w.number) for w in ws):
            break
        time.sleep(0.3)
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
                     titles=None, computer=None) -> list[AppWindow]:
    """Normal on-screen windows of every process named ``name``, front to back."""
    ws = [w for w in windows() if w.layer == 0 and w.bounds[2] > MIN_SIZE and w.bounds[3] > MIN_SIZE]
    names: dict[int, str] = {}
    mine = [w for w in ws if names.setdefault(w.pid, app_name_of(w.pid)) == name]
    if titles is None:
        def titles(pids):
            return app_titles(pids, computer, name)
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


# ---- the driver's view of the app's windows ------------------------------------------------------

_WINDOW_LINE = re.compile(r"^\s*(\d+) standard window (.*?)"
                          r"(?:, (?:Actions|Secondary Actions|Activate|Document|URL|Shortcut): .*)?$", re.M)
_HEADER_WINDOW = re.compile(r"^Window (\d+)\b")
_BOUNDS = re.compile(r'"geometry\.bounds": (\{[^}]*\})')
_MENU_BAR_ITEM = re.compile(r"^\s*\d+ menu bar item (.+)$", re.M)


def _instances(computer, app_name: str) -> list:
    """The driver's app ids of every running instance named ``app_name``."""
    try:
        cat = computer.list_windows(app_name=app_name)["windows"]
    except Exception:  # noqa: BLE001
        return []
    return sorted({w["app_id"] for w in cat})


def _window_indexes(text: str) -> list[int]:
    head = text.split("\n", 40)[:40]
    ks = [int(m.group(1)) for m in (_HEADER_WINDOW.match(line) for line in head) if m]
    return sorted(set(ks)) or [0]


def driver_windows(computer, app_name: str) -> list[tuple[str, tuple[float, float, float, float]]]:
    """(title, bounds) of every window of every instance of the app, read through the driver."""
    out = []
    for aid in _instances(computer, app_name):
        try:
            app = computer.app(aid)
            for k in _window_indexes(app.read(view="tree").text):
                r = app.read(view="tree", window=k)
                m = _WINDOW_LINE.search(r.text)
                if not m:
                    continue
                b = _BOUNDS.search(r.read_details(element=int(m.group(1))).text)
                if b:
                    d = json.loads(b.group(1))
                    out.append((m.group(2), (d["x"], d["y"], d["width"], d["height"])))
        except Exception:  # noqa: BLE001 - a title we cannot read stays empty
            continue
    return out


def driver_menu_raise(computer, app_name: str, title: str) -> str | None:
    """Bring the window titled ``title`` forward with the app's own window menu (the menu that lists
    the open windows by title), pressed through the driver. Returns what went wrong, or None."""
    for aid in _instances(computer, app_name):
        app = computer.app(aid)
        text = app.read(view="tree").text
        if title not in text:
            continue
        # The window menu is normally the last menu before Help: look from the right.
        for menu in reversed(_MENU_BAR_ITEM.findall(text)):
            try:
                items = app.read(view="tree", menu_path=[menu.strip()]).text
            except Exception:  # noqa: BLE001
                continue
            m = re.search(rf"^\s*(\d+) \S+ {re.escape(title)}$", items, re.M)
            if m:
                try:
                    app.element(int(m.group(1))).perform_action("AXPress")
                except Exception as e:  # noqa: BLE001 - e.g. the menu item was rebuilt; the caller checks the result
                    return f"pressing {title!r} in the {menu} menu failed: {str(e).splitlines()[0]}"
                return None
        return f"no menu of {app_name} lists a window titled {title!r}"
    return f"no {app_name} instance has a window titled {title!r}"


# ---- bring a window to the front ---------------------------------------------------------------

def activate_process(pid: int) -> str | None:
    """Make ``pid`` the active app (NSRunningApplication; no Accessibility grant needed). Its own
    front window comes forward."""
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    get = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)(("objc_msgSend", objc))
    act = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(("objc_msgSend", objc))
    app = get(objc.objc_getClass(b"NSRunningApplication"),
              objc.sel_registerName(b"runningApplicationWithProcessIdentifier:"), pid)
    if not app:
        return f"no running app with pid {pid}"
    return None if act(app, objc.sel_registerName(b"activateWithOptions:"), 0) else f"pid {pid} refused to activate"


def _front_number(windows) -> int | None:
    f = next((x for x in windows() if x.layer == 0 and x.bounds[2] > MIN_SIZE and x.bounds[3] > MIN_SIZE), None)
    return f.number if f else None


def _wait_front(w: AppWindow, windows, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while True:
        if _front_number(windows) == w.number:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.05)


def raise_window(w: AppWindow, app_name: str = "", *, computer=None, timeout: float = 2.0,
                 windows=on_screen_windows, activate: Callable[[int], str | None] = activate_process,
                 menu_raise: Callable[..., str | None] = driver_menu_raise) -> str | None:
    """Bring window ``w`` to the front without any Accessibility grant of this process: activate its
    process (enough when it is that process's front window, e.g. a second instance of the app), then,
    if another window of the same process is still in front, press its entry in the app's window
    menu through the CUA driver. Returns what went wrong, or None once the window server shows ``w``
    as the frontmost normal window."""
    if _front_number(windows) == w.number:
        return None
    err = activate(w.pid)
    if err is None and _wait_front(w, windows, min(timeout, 1.0)):
        return None
    if computer is None:
        return err or f"window {w.label()!r} is behind another window of its app and no driver was given"
    for _ in range(2):  # a menu rebuilt between read and press fails once; read it again
        err = menu_raise(computer, app_name, w.title)
        if err is None and _wait_front(w, windows, timeout):
            return None
    if err:
        return err
    return f"window {w.label()!r} did not come to the front"
