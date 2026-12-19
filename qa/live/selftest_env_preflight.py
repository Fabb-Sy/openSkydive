"""Offline self-test of env_preflight.py: its verdicts on made-up desktops and its parsers on captured command output.
No desktop, no screen stream, no model: python3 qa/live/selftest_env_preflight.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bridge"))
import env_preflight as ep  # noqa: E402
from openskydive_bridge import screen_stream as ss  # noqa: E402  (only its argument list is built: no helper runs)

failures = []
TITLE = "demo-form-r1"


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def page(app="Google Chrome", title=TITLE, layer=0, on_screen=None):
    w = {"app": app, "title": title, "layer": layer}
    if on_screen is not None:
        w["on_screen"] = on_screen
    return w


def fit(**changes):
    facts = ep.Facts(locked=False, display_off=False, frame_spread=40.0, frame_mean=120.0,
                     windows=[page(), page("Finder", "Desktop")], cpu_busy=12.0)
    for k, v in changes.items():
        setattr(facts, k, v)
    return facts


def by_name(checks):
    return {c.name: c for c in checks}


def verdicts():
    checks = ep.judge(fit(), TITLE, "Google Chrome")
    check("a ready desktop is fit", ep.valid(checks) and all(c.ok for c in checks), str(checks))
    cases = {
        "locked screen": (fit(locked=True), "lock"),
        "display off (X11 DPMS)": (fit(display_off=True), "screen"),
        "a flat black picture (asleep)": (fit(frame_spread=0.4, frame_mean=0.0), "screen"),
        "a flat grey picture (blank)": (fit(frame_spread=1.0, frame_mean=128.0), "screen"),
        "no stream": (fit(stream_error="ScreenStreamUnavailable: not built", frame_spread=None), "stream"),
        "the page not loaded": (fit(windows=[page("Google Chrome", "New Tab")]), "page"),
        "two windows of the page": (fit(windows=[page(), page()]), "page"),
        "the page's only window minimized or hidden (on_screen false)": (fit(windows=[page(on_screen=False)]), "page"),
        "#181: the page in Edge": (fit(windows=[page("Microsoft Edge")]), "browser"),
        "busy processors": (fit(cpu_busy=97.0), "cpu"),
    }
    for name, (facts, failing) in cases.items():
        checks = by_name(ep.judge(facts, TITLE, "Google Chrome"))
        check(f"invalid: {name} fails {failing}", checks[failing].ok is False and not ep.valid(list(checks.values())),
              str(checks[failing]))
    checks = by_name(ep.judge(fit(windows=[page(on_screen=True), page(on_screen=False)]), TITLE, "Google Chrome"))
    check("one window of the page on screen and one hidden of the same title: the page is the one on screen",
          checks["page"].ok is True and ep.valid(list(checks.values())), str(checks["page"]))
    check("a hidden page window is named in the failure",
          "1 minimized or hidden" in by_name(ep.judge(fit(windows=[page(on_screen=False)]), TITLE, "x"))["page"].detail)
    checks = by_name(ep.judge(fit(windows=[page(layer=25), page()]), TITLE, "Google Chrome"))
    check("a window of the page's title on another layer (a menu, a tooltip) is not the page", checks["page"].ok is True)
    unknown = ep.judge(fit(locked=None, display_off=None, windows=None, cpu_busy=None), TITLE, "Google Chrome")
    check("what a platform cannot read is not checked and does not make the run invalid",
          ep.valid(unknown) and {c.name for c in unknown if c.ok is None} == {"lock", "page", "browser", "cpu"}, str(unknown))
    no_lock = by_name(unknown)["lock"]
    check("a lock state that could not be read is not checked and says so, not 'unlocked'",
          no_lock.ok is None and "not" in no_lock.detail and "unlocked" not in by_name(unknown)["screen"].detail,
          str(unknown))
    gone = by_name(ep.judge(fit(stream_error="x", frame_spread=None), TITLE, "Google Chrome"))
    check("a stream that gave no picture leaves the screen not checked, and fails stream",
          (gone["screen"].ok, gone["stream"].ok) == (None, False))
    for app in ("Google Chrome", "chrome.exe", "chrome", "google-chrome", "google-chrome-stable"):
        check(f"{app!r} is Google Chrome", ep._same_browser(app, "Google Chrome"))
    check("msedge.exe is Microsoft Edge, not Chrome",
          ep._same_browser("msedge.exe", "Microsoft Edge") and not ep._same_browser("msedge.exe", "Google Chrome"))
    check("Chromium is not Google Chrome", not ep._same_browser("chromium", "Google Chrome"))


IOREG_UNLOCKED = '''+-o Root  <class IORegistryEntry, id 0x100000100, retain 40>
    {
      "IOConsoleUsers" = ({"kCGSSessionOnConsoleKey"=Yes,"kSCSecuritySessionID"=100015,"kCGSessionLoginDoneKey"=Yes,"kCGSSessionSystemSafeBoot"=No,"kCGSSessionUserIDKey"=501})
    }
'''
IOREG_LOCKED = IOREG_UNLOCKED.replace('"kCGSSessionOnConsoleKey"=Yes', '"CGSSessionScreenIsLocked"=Yes,"kCGSSessionOnConsoleKey"=Yes')
XSET = '''Keyboard Control:
  auto repeat:  on    key click percent:  0    LED mask:  00000000
DPMS (Energy Star):
  Standby: 600    Suspend: 600    Off: 600
  DPMS is Enabled
  Monitor is {}
'''


TOP = """Processes: 712 total, 3 running, 709 sleeping, 3711 threads
2026/12/19 10:00:00
Load Avg: 2.10, 2.30, 2.40
CPU usage: 3.79% user, 10.84% sys, 85.36% idle
SharedLibs: 600M resident
Processes: 712 total, 2 running, 710 sleeping, 3709 threads
2026/12/19 10:00:02
Load Avg: 2.10, 2.30, 2.40
CPU usage: 11.26% user, 9.06% sys, 79.68% idle
SharedLibs: 600M resident
"""


def helper_refuses(platform, args):
    """Why that platform's helper would exit with "usage", or None. Copied from the helpers' own argument checks:
    bridge/native/screen-stream-win/ScreenStream.cs (--scale must be 1; --window refused, a region only) and
    bridge/native/screen-stream-linux/screen_stream.c (scaling refused; a region refused; --window required)."""
    def value(flag):
        return args[args.index(flag) + 1] if flag in args else None
    scale = value("--scale")
    if platform == "win32":
        if scale is not None and abs(float(scale) - 1) > 1e-3:
            return "--scale must be 1 on Windows"
        if "--window" in args:
            return "the Windows screen stream captures a region only"
        if "--rect" not in args:
            return "no region"
    if platform == "linux":
        if scale is not None and abs(float(scale) - 1) > 1e-6:
            return "scaling is not offered on Linux"
        if "--rect" in args:
            return "a region of the screen is not offered on Linux"
        if "--window" not in args:
            return "give --window"
    return None


DISPLAYS = [{"x": 0, "y": 0, "width": 1920, "height": 1080, "main": True}]
WINDOWS = [{"id": 4194307, "app": "google-chrome", "title": TITLE, "layer": 0}, {"id": 9, "app": "xterm", "title": "~"}]


def stream_requests():
    for platform in ("darwin", "win32", "linux"):
        request = ep.stream_request(platform, DISPLAYS, WINDOWS, TITLE)
        args = ss.ScreenStream(**request)._args if isinstance(request, dict) else []
        refused = helper_refuses(platform, args)
        check(f"{platform}: the helper accepts what the preflight asks for", isinstance(request, dict) and not refused,
              f"{request} -> {refused}")
    check("the old one-size request (the main display at scale 0.25) is refused on Windows and Linux",
          all(helper_refuses(p, ss.ScreenStream(region=(0, 0, 1920, 1080), fps=5, scale=0.25)._args)
              for p in ("win32", "linux")))
    check("linux: the stream is the page's window", ep.stream_request("linux", DISPLAYS, WINDOWS, TITLE)["window_id"] == 4194307)
    hidden = {**WINDOWS[0], "id": 77, "on_screen": False}
    check("linux: only a hidden page window, no stream to ask for",
          isinstance(ep.stream_request("linux", DISPLAYS, [hidden] + WINDOWS[1:], TITLE), str))
    check("linux: a shown and a hidden page window of the same title, the stream is the shown one",
          ep.stream_request("linux", DISPLAYS, [hidden, {**WINDOWS[0], "on_screen": True}], TITLE).get("window_id")
          == 4194307)
    check("linux: no page window, no stream to ask for (said, not guessed)",
          isinstance(ep.stream_request("linux", DISPLAYS, WINDOWS[1:], TITLE), str))
    said = ep.reason(OSError(r"no screen stream helper at /Users/zhangwei/.openskydive/screen-stream or C:\Users\张伟\x.exe"))
    check("a reason the stream did not start names no user's folder", "zhangwei" not in said and "张伟" not in said, said)
    check("macOS: a quarter of the main display", ep.stream_request("darwin", DISPLAYS, [], TITLE)["scale"] == 0.25)


def parsers():
    check("ioreg: unlocked", ep.parse_ioreg_locked(IOREG_UNLOCKED) is False)
    check("ioreg: locked", ep.parse_ioreg_locked(IOREG_LOCKED) is True)
    check("ioreg: no console user, not known", ep.parse_ioreg_locked("+-o Root") is None)
    check("xset: Monitor is On", ep.parse_xset_monitor(XSET.format("On")) is False)
    check("xset: Monitor is Off", ep.parse_xset_monitor(XSET.format("Off")) is True)
    check("xset: Monitor is in Standby counts as off", ep.parse_xset_monitor(XSET.format("in Standby")) is True)
    check("xset: no DPMS, not known", ep.parse_xset_monitor("Keyboard Control:\n  DPMS is Disabled\n") is None)
    check("/proc/stat: busy and total", ep.parse_proc_stat("cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 2 3 4\n") == (150, 1000))
    check("top: busy is 100 - idle of the last sample (the first is since boot)",
          abs(ep.parse_top_cpu(TOP) - 20.32) < 1e-9, str(ep.parse_top_cpu(TOP)))
    check("top: one sample only (no interval measured), not known",
          ep.parse_top_cpu(TOP.split("Processes:")[1]) is None)
    spread, mean = ep.spread_and_mean(bytes([0, 0, 255, 255]))
    check("picture spread: half black, half white", abs(spread - 127.5) < 1e-9 and abs(mean - 127.5) < 1e-9)
    check("picture spread: one colour is 0", ep.spread_and_mean(bytes([7] * 100))[0] == 0.0)


def private_titles():
    secret = page("Microsoft Word", TITLE + " notes - salary review.docx")
    detail = by_name(ep.judge(fit(windows=[secret]), TITLE, "x"))["page"].detail
    check("no page: other windows' titles are not printed, only how many are close", "salary" not in detail
          and "1 other window" in detail, detail)


class FakeKernel32:
    """GetSystemTimes as ctypes sees it: writes idle/kernel/user through the pointers and returns non-zero, or
    returns 0 and writes nothing when the call fails."""

    def __init__(self, samples):
        self.samples = list(samples)

    def GetSystemTimes(self, *refs):
        sample = self.samples.pop(0)
        if sample is None:
            return 0
        for ref, value in zip(refs, sample):
            ref._obj.value = value
        return 1


def windows_cpu(samples):
    import ctypes
    had = hasattr(ctypes, "windll")
    old_windll, old_platform, old_sleep = getattr(ctypes, "windll", None), sys.platform, ep.time.sleep
    ctypes.windll = type("windll", (), {"kernel32": FakeKernel32(samples)})()
    sys.platform, ep.time.sleep = "win32", lambda s: None
    try:
        return ep.read_cpu()
    finally:
        sys.platform, ep.time.sleep = old_platform, old_sleep
        if had:
            ctypes.windll = old_windll
        else:
            del ctypes.windll


def windows_cpu_reads():
    # idle, kernel (includes idle), user, in 100 ns ticks
    busy = windows_cpu([(1000, 2000, 500), (1250, 2400, 600)])
    check("Windows: 250 idle of 500 ticks reads 50% busy", busy is not None and abs(busy - 50.0) < 1e-6, str(busy))
    for name, samples in (("first", [None, (1250, 2400, 600)]), ("second", [(1000, 2000, 500), None]),
                          ("both", [None, None])):
        got = windows_cpu(samples)
        check(f"Windows: a failed GetSystemTimes ({name} sample) reads as unknown, not as busy", got is None, str(got))


def before_run_and_void():
    fit_read = lambda title: fit()
    env = ep.before_run(TITLE, read=fit_read)
    check("before_run: a fit desktop is valid, nothing failed", env["valid"] and env["failed"] == "", str(env))
    off = ep.before_run(TITLE, read=lambda title: fit(display_off=True, cpu_busy=90.0))
    check("before_run: an unfit desktop is invalid and names each failing check",
          not off["valid"] and off["failed"].startswith("screen: the display is off") and "cpu: 90%" in off["failed"],
          off["failed"])

    def broken(title):
        raise RuntimeError("no display")
    err = ep.before_run(TITLE, read=broken)
    check("before_run: a desktop that cannot be read is invalid, not a crash", not err["valid"]
          and err["failed"].startswith("read: the desktop could not be read: RuntimeError: no display"), err["failed"])
    calc = ep.before_run(None, read=lambda title: fit(windows=[]))
    check("before_run: a run with no page (Calculator) does not judge page or browser",
          calc["valid"] and {c["name"]: c["ok"] for c in calc["checks"]}["page"] is None, str(calc["checks"]))
    rec = ep.void_record(off, task="form", run=0)
    check("void_record: not ok, not valid, not run, with why", rec["ok"] is False and rec["valid"] is False
          and rec["ending"] == "not_run" and rec["env_invalid"] and rec["void"].startswith("environment invalid: screen"))


def bridge_task_gate():
    """qa/live's runner (bridge_task.run_once, also used by run_demo for calc and form): an unfit desktop sends no
    task, closes what it opened and records the run as environment invalid."""
    import bridge_task as bt

    sent, closed = [], []

    class Bridge:
        q = __import__("queue").Queue()

        def send(self, msg):
            sent.append(msg)

    class Page:
        def close(self):
            closed.append("page")

    class Chrome:
        def terminate(self):
            closed.append("chrome")

    asked = []

    browsers = []

    def unfit(title, browser="Google Chrome", own=None):
        asked.append(title)
        browsers.append(browser)
        return ep.before_run(title, browser, read=lambda t: fit(cpu_busy=95.0))

    saved = bt.prepare, bt.BROWSER_APP
    bt.BROWSER_APP = "Microsoft Edge"  # as demo_platform.install_calc sets it on Windows
    try:
        for task, opened, want_title in (("form", (Page(), Chrome()), bt.FORM_TITLE), ("calc", (None, None), None)):
            sent.clear(), closed.clear(), asked.clear()
            bt.prepare = lambda task, scratch, opened=opened: ({"reset_ok": True}, *opened)
            rec = bt.run_once(Bridge(), task, 0, Path("."), "x", ".", 5, check_env=unfit)
            check(f"bridge_task {task}: an unfit desktop sends no task", not sent, str(sent))
            check(f"bridge_task {task}: checks the right window ({want_title!r})", asked == [want_title], str(asked))
            check(f"bridge_task {task}: in the browser the form opens in (BROWSER_APP)", browsers[-1] == "Microsoft Edge",
                  str(browsers))
            check(f"bridge_task {task}: recorded as environment invalid", rec["valid"] is False and rec["ok"] is False
                  and rec["void"].startswith("environment invalid: ") and "cpu: 95%" in rec["void"], rec.get("void", ""))
            check(f"bridge_task {task}: what it opened is closed", closed == (["page", "chrome"] if opened[0] else []),
                  str(closed))
    finally:
        bt.prepare, bt.BROWSER_APP = saved


def review_225():
    """From the review of efd44b6: each fails on that code."""
    # Windows: the pages open in Edge, whose window the helper names msedge.exe
    edge = ep.before_run(TITLE, "Microsoft Edge", read=lambda t: fit(windows=[page("msedge.exe")]))
    check("browser: a page in msedge.exe is in Microsoft Edge", edge["valid"], edge["failed"])
    # Linux: Chromium's windows (WM_CLASS class Chromium or Chromium-browser), when the runner opened Chromium
    for app in ("Chromium", "Chromium-browser"):
        r = ep.before_run(TITLE, "Chromium", read=lambda t, app=app: fit(windows=[page(app)]))
        check(f"browser: a page in {app} is in Chromium", r["valid"], r["failed"])
    check("browser: Chrome for Testing's WM_CLASS is Google Chrome", ep._same_browser("Google-chrome-for-testing",
                                                                                     "Google Chrome"))
    check("browser: Chromium and Google Chrome are still told apart",
          not ep._same_browser("Chromium", "Google Chrome") and not ep._same_browser("Google-chrome", "Chromium"))
    check("browser: Edge is still not Chrome (#181)", not ep._same_browser("msedge.exe", "Google Chrome"))
    # Linux, the Calculator control: no page window, so nothing the Linux helper can capture: not checked
    check("stream: Linux with no page window asks for nothing (not checked)",
          ep.stream_request("linux", [], [page()], None) is None)
    calc = ep.judge(fit(windows=[], stream_skipped="no page window"), None, "Google Chrome")
    check("stream: not checked on a Linux Calculator run, and the run stays valid",
          by_name(calc)["stream"].ok is None and ep.valid(calc), str(calc))
    check("stream: Windows with no page window still captures the main display",
          isinstance(ep.stream_request("win32", DISPLAYS, [], None),
                     dict))

    # the bridge cannot be imported: the reason is still given, still without the user's folder name
    real = sys.modules.get("openskydive_bridge.local_status")
    sys.modules["openskydive_bridge.local_status"] = None  # import now raises ImportError
    try:
        def broken(title):
            raise FileNotFoundError("/Users/alice/x/screen-stream not found; C:\\Users\\bob\\y; /home/carol/z")
        err = ep.before_run(TITLE, read=broken)
    finally:
        sys.modules["openskydive_bridge.local_status"] = real
    check("read error with no bridge: invalid, named, and with no user's name", not err["valid"]
          and err["failed"].startswith("read: the desktop could not be read: FileNotFoundError")
          and not any(n in err["failed"] for n in ("alice", "bob", "carol")), err["failed"])

    # a busy processor that is the bridge itself (a local model it left running) is the system under test, measured
    # as the bridge tree's cpu time inside the check's own window
    rows = {10: (1, 5.0), 500: (1, 300.0), 501: (500, 200.0), 502: (501, 100.0), 900: (1, 40.0)}
    check("tree_seconds: the bridge and everything it started", ep.tree_seconds(rows, [500]) == 600.0)
    check("tree_seconds: a process that is gone is not known", ep.tree_seconds(rows, [7]) is None)
    check("parse /proc/<pid>/stat: a name with spaces and brackets", ep.parse_proc_pid_stat(
        "501 (python3 (x) y) S 500 501 501 0 -1 4194304 1 0 0 0 1200 300 0 0 20 0 1 0 1 1 1") == (501, 500, 1500))
    check("parse ps time", ep.parse_ps_time("1:02.50") == 62.5 and ep.parse_ps_time("1-02:00:00") == 93600.0
          and ep.parse_ps_time("x") is None)
    cpus = __import__("os").cpu_count() or 1
    check("window_share: cpu seconds used in the window, as % of all processors",
          abs(ep.window_share(600.0, 600.0 + cpus, 2.0) - 50.0) < 1e-6)

    saved = ep.read_locked, ep.read_screen, ep.read_cpu, ep.tree_cpu
    try:
        ep.read_locked, ep.read_screen = (lambda: (False, False)), (lambda facts, title: None)
        ep.read_cpu = lambda: (__import__("time").sleep(0.2), 72.0)[1]  # a 0.2 s window
        # the bridge idle now, after a cold start that used 600 cpu-s (ps's lifetime %cpu would say about 25% on
        # 8 cores over 300 s): 72% busy from something else, and nothing of it the bridge's
        ep.tree_cpu = lambda pids, it=iter([600.0, 600.0]): next(it)
        idle = ep.gather(TITLE, own=[500])
        ep.tree_cpu = lambda pids, it=iter([600.0, 600.0 + 0.14 * cpus]): next(it)  # 0.14 cpu-s per processor in 0.2 s: 70% or a bit less
        busy_bridge = ep.gather(TITLE, own=[500])
    finally:
        ep.read_locked, ep.read_screen, ep.read_cpu, ep.tree_cpu = saved
    check("cpu: an idle bridge with a heavy past, 72% busy from outside, is environment invalid",
          not ep.valid(ep.blame_cpu(ep.judge(idle, TITLE, "Google Chrome"), idle.cpu_busy, idle.own_busy))
          and idle.own_busy == 0.0, str(idle.own_busy))
    mine = ep.blame_cpu(ep.judge(busy_bridge, TITLE, "Google Chrome"), busy_bridge.cpu_busy, busy_bridge.own_busy)
    check("cpu: busy because the bridge works in the window counts the run (system under test)",
          40 < busy_bridge.own_busy <= 70 and ep.valid(mine) and "system under test" in by_name(mine)["cpu"].detail, str(busy_bridge.own_busy))
    busy = lambda t: fit(cpu_busy=90.0, own_busy=60.0)
    check("before_run: the bridge's share in the window passes on to blame_cpu",
          ep.before_run(TITLE, read=busy, own=[500])["valid"])
    check("before_run: without the bridge's pids nothing is blamed on it",
          not ep.before_run(TITLE, read=busy)["valid"])
    other = ep.before_run(TITLE, read=lambda t: fit(cpu_busy=90.0, own_busy=10.0), own=[500])
    check("cpu: busy because of something else is still environment invalid", not other["valid"]
          and other["failed"].startswith("cpu: 90%"), other["failed"])
    unknown = ep.before_run(TITLE, read=lambda t: fit(cpu_busy=90.0, own_busy=None), own=[500])
    check("cpu: the bridge's share unknown (Windows) is still environment invalid", not unknown["valid"])


def summarize_leaves_out_void_calls():
    """qa/live/summarize.py: an environment-invalid run sent no task, so no proxy call is its, even one at its time."""
    import json
    import tempfile

    import summarize

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "tasks").mkdir()
        void = ep.void_record({"failed": "cpu: 95% busy", "checks": []}, task="form", run=0, cold=True)
        void.update(start=100.0, end=100.0)
        good = {"task": "form", "run": 1, "cold": False, "start": 200.0, "end": 210.0, "wall_s": 10.0, "ok": True,
                "valid": True}
        (out / "tasks" / "runs.jsonl").write_text(json.dumps(void) + "\n" + json.dumps(good) + "\n")
        calls = [{"start": t, "ms": 500, "status": 200, "usage": {"input_tokens": 10}} for t in (100.0, 100.02, 205.0)]
        (out / "proxy.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
        rows = {r["run"]: r for r in summarize.task_runs(out)}
    check("summarize: an environment-invalid run counts no call, even ones at its time", rows[0]["calls"] == 0
          and rows[0]["in_tok"] == 0, str(rows[0].get("calls")))
    check("summarize: a valid run still counts its call", rows[1]["calls"] == 1, str(rows[1].get("calls")))


def cli_exit_codes():
    orig = ep.gather
    try:
        ep.gather = lambda title: fit()
        check("exit 0 on a fit desktop", ep.main(["--title", TITLE]) == 0)
        ep.gather = lambda title: fit(windows=[page("Microsoft Edge")])
        check(f"exit {ep.INVALID} (environment invalid) on an unfit one", ep.main(["--title", TITLE, "--json"]) == ep.INVALID)
    finally:
        ep.gather = orig


if __name__ == "__main__":
    verdicts()
    parsers()
    stream_requests()
    private_titles()
    windows_cpu_reads()
    before_run_and_void()
    bridge_task_gate()
    review_225()
    summarize_leaves_out_void_calls()
    cli_exit_codes()
    print(("FAIL  " if failures else "PASS  ") + f"{len(failures)} failed")
    sys.exit(1 if failures else 0)
