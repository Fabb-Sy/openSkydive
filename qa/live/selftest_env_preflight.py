"""Offline self-test of env_preflight.py: its verdicts on made-up desktops and its parsers on captured command output.
No desktop, no screen stream, no model: python3 qa/live/selftest_env_preflight.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import env_preflight as ep  # noqa: E402

failures = []
TITLE = "demo-form-r1"


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def page(app="Google Chrome", title=TITLE, layer=0):
    return {"app": app, "title": title, "layer": layer}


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
        "locked screen": (fit(locked=True), "screen"),
        "display off (X11 DPMS)": (fit(display_off=True), "screen"),
        "a flat black picture (asleep)": (fit(frame_spread=0.4, frame_mean=0.0), "screen"),
        "a flat grey picture (blank)": (fit(frame_spread=1.0, frame_mean=128.0), "screen"),
        "no stream": (fit(stream_error="ScreenStreamUnavailable: not built", frame_spread=None), "stream"),
        "the page not loaded": (fit(windows=[page("Google Chrome", "New Tab")]), "page"),
        "two windows of the page": (fit(windows=[page(), page()]), "page"),
        "#181: the page in Edge": (fit(windows=[page("Microsoft Edge")]), "browser"),
        "busy processors": (fit(cpu_busy=97.0), "cpu"),
    }
    for name, (facts, failing) in cases.items():
        checks = by_name(ep.judge(facts, TITLE, "Google Chrome"))
        check(f"invalid: {name} fails {failing}", checks[failing].ok is False and not ep.valid(list(checks.values())),
              str(checks[failing]))
    checks = by_name(ep.judge(fit(windows=[page(layer=25), page()]), TITLE, "Google Chrome"))
    check("a window of the page's title on another layer (a menu, a tooltip) is not the page", checks["page"].ok is True)
    unknown = ep.judge(fit(locked=None, display_off=None, windows=None, cpu_busy=None), TITLE, "Google Chrome")
    check("what a platform cannot read is not checked and does not make the run invalid",
          ep.valid(unknown) and {c.name for c in unknown if c.ok is None} == {"page", "browser", "cpu"}, str(unknown))
    check("a stream that gave no picture leaves the screen not checked, and fails stream",
          [(c.name, c.ok) for c in ep.judge(fit(stream_error="x", frame_spread=None), TITLE, "Google Chrome")][:2]
          == [("screen", None), ("stream", False)])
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


def parsers():
    check("ioreg: unlocked", ep.parse_ioreg_locked(IOREG_UNLOCKED) is False)
    check("ioreg: locked", ep.parse_ioreg_locked(IOREG_LOCKED) is True)
    check("ioreg: no console user, not known", ep.parse_ioreg_locked("+-o Root") is None)
    check("xset: Monitor is On", ep.parse_xset_monitor(XSET.format("On")) is False)
    check("xset: Monitor is Off", ep.parse_xset_monitor(XSET.format("Off")) is True)
    check("xset: Monitor is in Standby counts as off", ep.parse_xset_monitor(XSET.format("in Standby")) is True)
    check("xset: no DPMS, not known", ep.parse_xset_monitor("Keyboard Control:\n  DPMS is Disabled\n") is None)
    check("/proc/stat: busy and total", ep.parse_proc_stat("cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 2 3 4\n") == (150, 1000))
    check("ps: summed over all processors", abs(ep.parse_ps_cpu(" 0.0\n150.0\n 50.0\n", 4) - 50.0) < 1e-9)
    check("ps: capped at 100%", ep.parse_ps_cpu("900\n", 4) == 100.0)
    spread, mean = ep.spread_and_mean(bytes([0, 0, 255, 255]))
    check("picture spread: half black, half white", abs(spread - 127.5) < 1e-9 and abs(mean - 127.5) < 1e-9)
    check("picture spread: one colour is 0", ep.spread_and_mean(bytes([7] * 100))[0] == 0.0)


def cli_exit_codes():
    orig = ep.gather
    try:
        ep.gather = lambda: fit()
        check("exit 0 on a fit desktop", ep.main(["--title", TITLE]) == 0)
        ep.gather = lambda: fit(windows=[page("Microsoft Edge")])
        check(f"exit {ep.INVALID} (environment invalid) on an unfit one", ep.main(["--title", TITLE, "--json"]) == ep.INVALID)
    finally:
        ep.gather = orig


if __name__ == "__main__":
    verdicts()
    parsers()
    cli_exit_codes()
    print(("FAIL  " if failures else "PASS  ") + f"{len(failures)} failed")
    sys.exit(1 if failures else 0)
