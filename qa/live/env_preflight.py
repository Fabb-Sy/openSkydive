"""Is this desktop fit for a live run? Checked just before the first run; when it is not, the run is marked
ENVIRONMENT INVALID, not failed: what went wrong was the desktop, not the agent.

  bridge/.venv/bin/python qa/live/env_preflight.py --title "<the page's window title>" --browser "Google Chrome"

Each check comes from a run that went wrong on a desktop that was not ready:
  lock       the screen is not locked (macOS only: elsewhere it is not checked)
  screen     the display is on, and a picture of it is not one flat colour (the display had gone to sleep, and every
             picture the agent got was blank)
  stream     the screen stream helper starts and gives a frame (it had not been built, or Screen Recording was off).
             It is asked for what each platform's helper offers: the main display at a quarter of its pixels on macOS,
             the main display at its own pixels on Windows (scale 1 only), the page's window at its own pixels on
             Linux (a window only, scale 1 only; a run with no page, the Calculator control, is not checked there)
  page       a window titled --title is on screen, so the page has loaded (the page sets its title when it is ready)
  browser    that window belongs to --browser (#181: the form opened in Microsoft Edge, while the task named Chrome)
  cpu        the processors are mostly idle (local text recognition had held every core, and the agent was slow).
             Processor use of the bridge itself and what it started is the system under test, not the environment
A check that cannot be made on this platform is reported as not checked and does not make the run invalid.

Prints one line per check, or JSON with --json. Exits 0 when the environment is fit, 3 when it is not.
Needs the bridge's Python (openskydive_bridge.screen_stream); judge() and the parsers need nothing.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass

INVALID = 3  # exit code: the environment, not the agent
CPU_BUSY_MOST = 50.0  # % of all processors, averaged over CPU_SAMPLE_S
CPU_SAMPLE_S = 2.0
FLAT_SPREAD = 3.0  # a picture whose pixel values spread less than this (standard deviation, 0-255) is one colour


@dataclass
class Facts:
    """What was read from the desktop; None where it could not be read on this platform."""
    locked: bool | None = None
    display_off: bool | None = None
    stream_error: str | None = None  # why no frame came; None with a frame
    stream_skipped: str | None = None  # why there was nothing to capture on this platform (not checked)
    frame_spread: float | None = None  # standard deviation of the frame's grey values
    frame_mean: float | None = None
    windows: list[dict] | None = None  # the helper's list: app, title, layer...
    cpu_busy: float | None = None  # % of all processors
    own_busy: float | None = None  # % of all processors the bridge and what it started used, in cpu_busy's window


@dataclass
class Check:
    name: str
    ok: bool | None  # None: not checked here
    detail: str


def judge(facts: Facts, title: str | None, browser: str) -> list[Check]:
    """The checks, from what was read. Pure: the offline tests call it with made-up facts."""
    out = []
    out.append(Check("lock", None if facts.locked is None else not facts.locked,
                     {None: "whether the screen is locked could not be read here", True: "the screen is locked",
                      False: "the screen is not locked"}[facts.locked]))
    if facts.display_off:
        out.append(Check("screen", False, "the display is off"))
    elif facts.frame_spread is None:
        out.append(Check("screen", None, "no picture to look at (see stream)"))
    elif facts.frame_spread < FLAT_SPREAD:
        out.append(Check("screen", False, f"the screen's picture is one flat colour (mean {facts.frame_mean:.0f}, "
                                          f"spread {facts.frame_spread:.1f}): asleep, blank or covered"))
    else:
        out.append(Check("screen", True, f"a picture with content (spread {facts.frame_spread:.1f})"
                         + (", display on" if facts.display_off is False else "")))

    if facts.stream_skipped:
        out.append(Check("stream", None, f"not checked: {facts.stream_skipped}"))
    else:
        out.append(Check("stream", facts.stream_error is None,
                         "gave a frame" if facts.stream_error is None else f"no frame: {facts.stream_error}"))

    if title is None:  # a run with no page, such as the Calculator task
        out += [Check("page", None, "this run has no page"), Check("browser", None, "this run has no page")]
    elif facts.windows is None:
        out += [Check("page", None, "the window list could not be read"), Check("browser", None, "see page")]
    else:
        pages = [w for w in facts.windows if is_page(w, title)]
        hidden = [w for w in facts.windows if w.get("title") == title and w.get("on_screen") is False]
        if not pages:
            # Counted, not printed: another window's title can name a private document.
            near = [w for w in facts.windows
                    if title and title[:12] in str(w.get("title")) and w.get("title") != title]
            out.append(Check("page", False, f"no window titled {title!r} on screen"
                             + (f" ({len(hidden)} minimized or hidden)" if hidden else "")
                             + (f" ({len(near)} other window(s) with a title close to it)" if near else "")
                             + "; the page has not loaded, or the window list has no titles (Screen Recording)"))
            out.append(Check("browser", None, "no page window to look at"))
        else:
            out.append(Check("page", len(pages) == 1, f"{len(pages)} window(s) titled {title!r} (want 1)"))
            apps = sorted({str(w.get("app", "")) for w in pages})
            right = all(_same_browser(a, browser) for a in apps)
            out.append(Check("browser", right, f"the page is in {', '.join(apps)} (want {browser})"))

    if facts.cpu_busy is None:
        out.append(Check("cpu", None, "the processors' use could not be read"))
    else:
        out.append(Check("cpu", facts.cpu_busy <= CPU_BUSY_MOST,
                         f"{facts.cpu_busy:.0f}% busy over {CPU_SAMPLE_S:g} s (want at most {CPU_BUSY_MOST:g}%)"))
    return out


def is_page(window: dict, title: str) -> bool:
    """A normal window with the page's title that is on screen. The Windows and Linux helpers say on_screen=false
    for a minimized, hidden or cloaked window; the macOS helper lists on-screen windows only."""
    return window.get("title") == title and window.get("layer", 0) == 0 and window.get("on_screen") is not False


def valid(checks: list[Check]) -> bool:
    return all(c.ok is not False for c in checks)


BROWSERS = (  # each browser's names: macOS's app name, Windows's process name, X11's WM_CLASS class
    ("google chrome", "chrome", "google-chrome", "google-chrome-stable", "google-chrome-for-testing"),
    ("microsoft edge", "msedge"),
    ("chromium", "chromium-browser"),
)


def _same_browser(app: str, browser: str) -> bool:
    """Whether the helper's app name is `browser`, by any of its names. Chrome and Chromium are told apart: the
    runners pass the browser they opened (demo_platform's browser_app)."""
    a, b = app.casefold().removesuffix(".exe"), browser.casefold().removesuffix(".exe")
    return a in next((names for names in BROWSERS if b in names), (b,))


# ---------------------------------------------------------------- reading the desktop

def parse_ioreg_locked(text: str) -> bool | None:
    """macOS: `ioreg -n Root -d1` lists the console session with CGSSessionScreenIsLocked=Yes while it is locked."""
    if "IOConsoleUsers" not in text:
        return None
    return bool(re.search(r'"CGSSessionScreenIsLocked"\s*=\s*Yes', text))


def parse_xset_monitor(text: str) -> bool | None:
    """X11: `xset q` says "Monitor is On" or "Monitor is Off" (or Standby, Suspend) when DPMS is on."""
    found = re.search(r"Monitor is (\w+)", text)
    return None if not found else found[1] != "On"


def parse_proc_stat(text: str) -> tuple[int, int]:
    """Linux: (busy, total) jiffies from /proc/stat's first line."""
    v = [int(x) for x in text.splitlines()[0].split()[1:]]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    return sum(v) - idle, sum(v)


def parse_top_cpu(text: str) -> float | None:
    """macOS: `top -l 2 -n 0 -s N` prints a "CPU usage: u% user, s% sys, i% idle" line per sample. The first is
    since boot; the last covers the N seconds between the two samples. Busy is 100 - idle of the last."""
    found = re.findall(r"CPU usage:.*?([0-9.]+)% idle", text)
    return None if len(found) < 2 else max(0.0, 100.0 - float(found[-1]))


def spread_and_mean(gray: bytes) -> tuple[float, float]:
    n = len(gray)
    mean = sum(gray) / n
    return (sum((g - mean) ** 2 for g in gray) / n) ** 0.5, mean


def _run(cmd: list[str]) -> str | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def read_locked() -> tuple[bool | None, bool | None]:
    if sys.platform == "darwin":
        text = _run(["ioreg", "-n", "Root", "-d1"])
        return (parse_ioreg_locked(text) if text else None), None
    if sys.platform.startswith("linux"):
        text = _run(["xset", "q"])
        return None, (parse_xset_monitor(text) if text else None)
    return None, None


def read_cpu() -> float | None:
    if sys.platform.startswith("linux"):
        with open("/proc/stat") as f:
            b0, t0 = parse_proc_stat(f.read())
        time.sleep(CPU_SAMPLE_S)
        with open("/proc/stat") as f:
            b1, t1 = parse_proc_stat(f.read())
        return 100.0 * (b1 - b0) / max(1, t1 - t0)
    if sys.platform == "win32":
        def times():
            idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
            if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                return None  # the call failed and wrote nothing: zeros here would read as 100% busy
            return idle.value, kernel.value + user.value  # kernel time includes idle time
        first = times()
        time.sleep(CPU_SAMPLE_S)
        second = times()
        if first is None or second is None or second[1] <= first[1]:
            return None
        return 100.0 * (1 - (second[0] - first[0]) / (second[1] - first[1]))
    if sys.platform == "darwin":
        text = _run(["top", "-l", "2", "-n", "0", "-s", f"{CPU_SAMPLE_S:g}"])
        return parse_top_cpu(text) if text else None
    return None


def stream_request(platform: str, displays: list[dict], windows: list[dict], title: str | None) -> dict | str | None:
    """What to ask this platform's helper for (ScreenStream's arguments), why there is nothing to ask for (a
    failure), or None when this run has nothing this helper can capture (Linux with no page window: the Calculator
    control), which is not checked.

    The helpers differ: macOS takes a region at any scale; Windows takes a region at scale 1 only
    (bridge/native/screen-stream-win/ScreenStream.cs, --scale); Linux takes one window at its own pixels only, no
    region and no scale (bridge/native/screen-stream-linux/screen_stream.c). The offline tests check the arguments
    these give against those limits."""
    if platform.startswith("linux"):
        if title is None:
            return None
        pages = [w for w in windows if is_page(w, title)]
        if len(pages) != 1:
            return f"{len(pages)} windows titled {title!r}: the Linux helper captures one window only"
        return {"window_id": int(pages[0]["id"]), "fps": 5}
    if not displays:
        return "the helper listed no display"
    display = next((d for d in displays if d.get("main")), displays[0])
    region = tuple(float(display[k]) for k in ("x", "y", "width", "height"))
    return {"region": region, "fps": 5, "scale": 1.0 if platform == "win32" else 0.25}


HOME_PATH = re.compile(r"(/Users/|/home/|[A-Za-z]:\\Users\\)[^/\\\s]+")


def reason(error: Exception) -> str:
    """Why something failed, with no user's folder in it (the helper's path carries the user name). Uses the
    bridge's own without_paths, or, when the bridge cannot be imported, takes out the user's folder name itself."""
    try:
        from openskydive_bridge.local_status import without_paths
    except Exception:  # noqa: BLE001 - the reason must still be given, and still without the user's name
        def without_paths(text: str) -> str:
            return HOME_PATH.sub(lambda m: m.group(1) + "…", text)

    return f"{type(error).__name__}: {without_paths(str(error))[:200]}"


def read_screen(facts: Facts, title: str) -> None:
    """The window list and one frame, through the bridge's screen stream helper."""
    from openskydive_bridge import screen_stream as ss

    try:
        facts.windows = ss.list_windows()
        request = stream_request(sys.platform, ss.list_displays(), facts.windows, title)
        if request is None:
            facts.stream_skipped = "the Linux helper captures one window, and this run has no page window"
            return
        if isinstance(request, str):
            facts.stream_error = request
            return
        with ss.ScreenStream(**request) as stream:
            frame = stream.wait_newer(0, timeout=5)
        if frame is None:
            facts.stream_error = "the helper started but gave no frame within 5 s"
            return
        gray = frame.image().convert("L").resize((64, 40)).tobytes()
        facts.frame_spread, facts.frame_mean = spread_and_mean(gray)
    except Exception as error:  # noqa: BLE001 - any reason the stream did not start is the finding
        facts.stream_error = reason(error)


def gather(title: str | None, own: list[int] | None = None) -> Facts:
    facts = Facts()
    facts.locked, facts.display_off = read_locked()
    read_screen(facts, title)
    before, start = (tree_cpu(own) if own else None), time.monotonic()
    facts.cpu_busy = read_cpu()
    after, wall = (tree_cpu(own) if own else None), time.monotonic() - start
    facts.own_busy = window_share(before, after, wall)
    return facts


def parse_proc_pid_stat(text: str) -> tuple[int, int, int] | None:
    """(pid, ppid, utime + stime in clock ticks) from a Linux /proc/<pid>/stat line. The name in brackets may hold
    spaces and brackets, so the fields are counted from its last closing bracket."""
    head, _, rest = text.rpartition(")")
    fields = rest.split()
    try:
        return int(head.split("(", 1)[0]), int(fields[1]), int(fields[11]) + int(fields[12])
    except (ValueError, IndexError):
        return None


def parse_ps_time(text: str) -> float | None:
    """Seconds from ps's cumulative cpu time ([[dd-]hh:]mm:ss[.cc])."""
    days, _, clock = text.strip().rpartition("-")
    try:
        parts = [float(p) for p in clock.split(":")]
        seconds = sum(p * 60 ** i for i, p in enumerate(reversed(parts)))
        return seconds + (int(days) * 86400 if days else 0)
    except ValueError:
        return None


def tree_seconds(rows: dict[int, tuple[int, float]], pids: list[int]) -> float | None:
    """The cpu seconds of `pids` and everything they started, from {pid: (ppid, seconds)}."""
    mine = set(pids) & set(rows)
    if not mine:
        return None
    grew = True
    while grew:
        more = {pid for pid, (ppid, _) in rows.items() if ppid in mine} - mine
        mine |= more
        grew = bool(more)
    return sum(rows[p][1] for p in mine)


def tree_cpu(pids: list[int]) -> float | None:
    """Cumulative cpu seconds of the processes `pids` and everything they started, now (Linux: /proc; macOS: ps);
    None where it cannot be read (Windows)."""
    import os
    from pathlib import Path

    rows = {}
    if sys.platform.startswith("linux"):
        tick = os.sysconf("SC_CLK_TCK")
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                found = parse_proc_pid_stat(stat.read_text())
            except OSError:  # it ended while being read
                continue
            if found:
                rows[found[0]] = (found[1], found[2] / tick)
    elif sys.platform == "darwin":
        for line in (_run(["ps", "-A", "-o", "pid=,ppid=,time="]) or "").splitlines():
            parts = line.split()
            seconds = parse_ps_time(parts[2]) if len(parts) == 3 and parts[0].isdigit() else None
            if seconds is not None and parts[1].isdigit():
                rows[int(parts[0])] = (int(parts[1]), seconds)
    else:
        return None
    return tree_seconds(rows, pids)


def window_share(before: float | None, after: float | None, wall: float) -> float | None:
    """The % of all processors used between two tree_cpu readings `wall` seconds apart: the processes' use inside
    the cpu check's own window, not their lifetime average (ps's %cpu on Linux), which a busy start inflates."""
    import os

    if before is None or after is None or wall <= 0:
        return None
    return max(0.0, after - before) * 100.0 / (wall * (os.cpu_count() or 1))


def blame_cpu(checks: list[Check], busy: float | None, own: float | None) -> list[Check]:
    """A busy processor that the system under test itself keeps busy (the bridge, a local model it left running) is
    not the environment: without it the processors would be idle enough, so the run counts, slow as it may be."""
    if busy is None or own is None or busy - own > CPU_BUSY_MOST:
        return checks
    return [Check("cpu", True, f"{busy:.0f}% busy, {own:.0f}% of it the bridge and what it started (the system "
                               f"under test, not the environment)") if c.name == "cpu" and c.ok is False else c
            for c in checks]


def before_run(title: str | None, browser: str = "Google Chrome", read=None, own: list[int] | None = None) -> dict:
    """For a live runner, just before it sends a run's task: {"valid", "checks", "failed"}. "failed" says which
    checks failed and why, for the run's record ("" when valid). Any error while reading the desktop is a failed
    check, not a crash of the suite. `browser`: the browser the page was opened in. `own`: the bridge's process
    ids, whose processor use, measured in the cpu check's window, is the system under test's (blame_cpu). `read`
    (default gather, given `own`) is replaced by the offline tests."""
    try:
        facts = read(title) if read else gather(title, own)
        checks = judge(facts, title, browser)
        if own:
            checks = blame_cpu(checks, facts.cpu_busy, facts.own_busy)
    except Exception as error:  # noqa: BLE001 - a desktop that cannot be read is not fit for a run
        checks = [Check("read", False, f"the desktop could not be read: {reason(error)}")]
    return {"valid": valid(checks), "checks": [asdict(c) for c in checks],
            "failed": "; ".join(f"{c.name}: {c.detail}" for c in checks if c.ok is False)}


def void_record(env: dict, **fields) -> dict:
    """The record of a run that was not sent because the environment was invalid: not ok, not valid, so no report
    counts it as a failure or a result, and no model or input call was made for it."""
    t = time.time()
    return {**fields, "start": t, "end": t, "wall_s": 0.0, "ending": "not_run", "n_events": 0, "ok": False,
            "valid": False, "env_invalid": True, "void": f"environment invalid: {env['failed']}", "env": env["checks"],
            "asked": 0, "questions": [], "paused": None, "agent_claimed_done": False}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--title", required=True, help="the page's window title")
    ap.add_argument("--browser", default="Google Chrome", help="the browser the task names")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    checks = judge(gather(a.title), a.title, a.browser)
    fit = valid(checks)
    if a.json:
        print(json.dumps({"valid": fit, "checks": [asdict(c) for c in checks]}, ensure_ascii=False))
    else:
        for c in checks:
            print({True: "PASS ", False: "FAIL ", None: "SKIP "}[c.ok] + f" {c.name:8} {c.detail}")
        print("environment fit for a live run" if fit else "ENVIRONMENT INVALID: runs now would not count")
    return 0 if fit else INVALID


if __name__ == "__main__":
    sys.exit(main())
