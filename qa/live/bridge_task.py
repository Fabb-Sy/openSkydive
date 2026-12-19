"""Run one task config (calc or form) through the real bridge: 1 cold run + N warm runs in one bridge process.

Run with the bridge venv's python (it must import openskydive_bridge and openskydive):
  python bridge_task.py --task calc|form --agent default|fast --runs 3 --out DIR

The agent and model come from the environment that run.py sets (OPENSKYDIVE_AGENT, OPENSKYDIVE_PROVIDER,
OPENSKYDIVE_MODEL, ...). Success is decided here from the app, never from the agent's own words:
  calc  Calculator is quit and reopened, then cleared (Escape twice, it restores its last result on launch);
        its display, read from the accessibility tree through the same desktop driver, must be 0 before the
        run and exactly 84 after it.
  form  the suite's form page (form_page.py) is served from this process in a fresh Chrome --app window; after the run
        its server-side state must equal {name: Ada, fruit: Banana, starred: true, submitted: true}.
A run in which the bridge reports "paused" (it saw mouse/keyboard input) is stopped and marked invalid.

The bridge asks before risky steps (and, where that change is merged, before a step takes over the mouse and
keyboard). --confirm says how the suite answers: allow (default) answers Allow at once, skip answers Skip, off
starts the bridge with --no-confirm so it never asks. Each run records how many times it was asked and what.
"""
import argparse, json, os, queue, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

from anthropic_proxy import wants_proxy

ENDINGS = ("done", "failed", "stopped")
CONFIRM = ("allow", "skip", "off")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# The form's browser flags and environment past macOS's: qa/demo/demo_platform.install_calc sets this platform's
# (Linux: the window's tree for the driver, no keyring wait, and its sandbox flags).
FORM_FLAGS = []
FORM_ENV = None  # a dict of the whole environment, or None for this process's
TASKS = {
    "calc": "Compute 12 times 7 in Calculator. Press AC first to clear it.",
    "form": "In the form in the Google Chrome window, type the name Ada, pick Banana, light the star, then submit the form.",
}
FORM_GOAL = {"name": "Ada", "fruit": "Banana", "starred": True, "submitted": True}
TASK_RUNS = Path.home() / "Library/Caches/openskydive/task-runs"  # the fast agent's own per-run records
INPUT_TAP = Path(__file__).resolve().parents[2] / "agent/native/dist/SkydiveInput.app/Contents/MacOS/skydive-input"


def calc_tree(clear=False) -> str:
    """Calculator's accessibility tree, read through the same desktop driver the agents use.
    clear=True presses Escape twice first (Calculator's AC): Calculator restores its last result on launch."""
    from computer_use import Computer
    with Computer() as c:
        app = c.app("Calculator")
        if clear:  # the driver sends keys only to an app it has just observed
            app.read(view="tree")
            app.press_key("escape"); time.sleep(0.2); app.press_key("escape"); time.sleep(0.5)
        return app.read(view="tree").text


TEXT_LINE = re.compile(r"^\s*\d+ text (.*)$", re.M)


def calc_display(tree: str):
    """The main display: the last text element above the keypad (the one before is the previous expression)."""
    texts = [t.replace("\u200e", "").replace("\u200f", "").strip() for t in TEXT_LINE.findall(tree)]
    return texts[-1] if texts else None


def windows(*owners):
    """Bounds of the task's windows and of any Dock overlay, recorded per run (a guard refusal is then explainable)."""
    r = subprocess.run(["swift", str(Path(__file__).with_name("windows.swift")), *owners], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"error": (r.stderr or r.stdout)[-200:]}


def prepare(task, scratch):
    if task == "calc":
        subprocess.run(["osascript", "-e", 'tell application "Calculator" to quit'], check=False)
        time.sleep(1.0)
        subprocess.run(["open", "-a", "Calculator"], check=True)
        time.sleep(2.0)
        before = calc_tree(clear=True)
        return {"before_tree": before, "reset_ok": calc_display(before) == "0"}, None, None
    sys.path.insert(0, str(Path(__file__).parent))
    from form_page import DryPage
    page = DryPage().start()
    profile = Path(scratch) / "chrome-form-profile"
    shutil.rmtree(profile, ignore_errors=True)
    (profile / "Default").mkdir(parents=True)
    (profile / "Default" / "Preferences").write_text(json.dumps({"translate": {"enabled": False}}))
    chrome = subprocess.Popen([CHROME, f"--user-data-dir={profile}", f"--app={page.url}", "--window-position=80,60",
                               "--window-size=900,900", "--no-first-run", "--no-default-browser-check",
                               "--disable-features=Translate,TranslateUI", "--lang=en-US", *FORM_FLAGS],
                              env=FORM_ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4.0)
    return {"before_state": dict(page.state), "reset_ok": page.state == {}}, page, chrome


def answer_for(ev, policy, task):
    """The suite's answer to a bridge "confirm" event, or None for any other event or with --confirm off."""
    if ev.get("type") != "confirm" or policy == "off":
        return None
    return {"type": "answer", "task": task, "id": ev.get("id"), "allow": policy == "allow"}


class Bridge:
    """One bridge process for all runs of a config; run 0 pays the start-up (agent build, model load)."""

    def __init__(self, out, label, diag=False, confirm="allow"):
        self.err = open(out / f"{label}.bridge.stderr.log", "w")
        flags = ["--no-confirm"] if confirm == "off" else []
        env, cmd = os.environ.copy(), [sys.executable, "-m", "openskydive_bridge", *flags]
        if wants_proxy(env):  # a provider's own address replaced by a recording proxy (anthropic_proxy.py)
            cmd = [sys.executable, str(Path(__file__).with_name("anthropic_proxy.py")), *flags]
        self.tap = None
        if diag:  # log the pause check's decisions and every input event (diagnosis only)
            env["QA_DIAG_LOG"] = str(out / f"{label}.handsoff.jsonl")
            cmd = [sys.executable, str(Path(__file__).with_name("diag_bridge.py")), *flags]
            if INPUT_TAP.exists():  # every input event, from the fast agent's tap (only where agent/ is built)
                self.tap_out = open(out / f"{label}.input.jsonl", "w")
                self.tap = subprocess.Popen([str(INPUT_TAP)], stdin=subprocess.PIPE, stdout=self.tap_out,
                                            stderr=subprocess.STDOUT)
            else:
                print(f"--diag: {INPUT_TAP} not built, so input events are not logged; the pause check's "
                      "decisions still are", file=sys.stderr)
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.err, text=True, env=env)
        self.q = queue.Queue()
        threading.Thread(target=lambda: [self.q.put((time.time(), l)) for l in self.p.stdout], daemon=True).start()

    def send(self, msg):
        self.p.stdin.write(json.dumps({"dir": "command", **msg}) + "\n")
        self.p.stdin.flush()

    def close(self):
        self.p.kill(); self.p.wait(); self.err.close()
        if self.tap:
            self.tap.stdin.close(); self.tap.wait(timeout=5); self.tap_out.close()


def outcome(ending: str, oracle_ok: bool, reset_ok: bool, paused) -> tuple[bool, bool]:
    """(ok, valid) of one run: ok needs the app in the goal state and the agent to have ended with done;
    an ending of failed, stopped or timeout is a failure even when the app looks right."""
    return oracle_ok and reset_ok and ending == "done", paused is None and reset_ok


def belongs(ev: dict, tag: str) -> bool:
    """Whether a bridge event is about this run; a late event of an earlier run (its stopped) is not."""
    return ev.get("task") in (None, tag)


FORM_TITLE = "Planner test page"  # form_page.html's <title>: the window the environment check looks for
BROWSER_APP = "Google Chrome"  # the browser the form opens in; qa/demo/demo_platform.install_calc sets this platform's


def run_once(bridge, task, n, out, label, scratch, timeout, confirm="allow", check_env=None):
    """One run. Just before the task is sent, env_preflight checks the desktop; when it is not fit, the task is not
    sent and the run is recorded as environment invalid (void_record), not as a failure. `check_env` (default
    env_preflight.before_run) is replaced by the offline tests."""
    pre, page, chrome = prepare(task, scratch)
    if check_env is None:
        from env_preflight import before_run as check_env
    env = check_env(None if task == "calc" else FORM_TITLE, browser=BROWSER_APP,
                    own=[bridge.p.pid] if getattr(bridge, "p", None) else None)
    if not env["valid"]:
        from env_preflight import void_record
        if page is not None:
            page.close()
        if chrome is not None:
            chrome.terminate()
        return void_record(env, task=task, run=n, cold=n == 0, reset_ok=pre["reset_ok"], confirm=confirm)
    while not bridge.q.empty():
        bridge.q.get_nowait()
    tag = f"qa{n}"
    events, paused, questions = [], None, []
    runs_before = set(TASK_RUNS.glob("*")) if TASK_RUNS.exists() else set()
    wins = windows("计算器", "Calculator", "Google Chrome")  # measured before the clock starts
    t0 = time.time()
    bridge.send({"type": "start", "task": tag, "text": TASKS[task], "mode": "act"})
    deadline = t0 + timeout
    while not events or events[-1]["ev"].get("type") not in ENDINGS:
        left = deadline - time.time()
        if left <= 0:
            events.append({"t": time.time(), "ev": {"type": "timeout"}})
            bridge.send({"type": "stop", "task": tag})
            break
        try:
            t, line = bridge.q.get(timeout=left)
        except queue.Empty:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict) or not belongs(ev, tag):
            continue
        events.append({"t": t, "ev": ev})
        reply = answer_for(ev, confirm, tag)
        if reply is not None:
            questions.append(ev.get("question"))
            bridge.send(reply)
        if ev.get("type") == "paused" and paused is None:
            paused = ev.get("reason")
            bridge.send({"type": "stop", "task": tag})
            deadline = min(deadline, time.time() + 15)
    t_end = events[-1]["t"]
    time.sleep(1.0)
    rec = {"task": task, "run": n, "cold": n == 0, "windows_before": wins, "start": t0, "end": t_end, "wall_s": round(t_end - t0, 2),
           "ending": events[-1]["ev"].get("type"), "end_event": events[-1]["ev"], "n_events": len(events),
           "reset_ok": pre["reset_ok"], "paused": paused, "confirm": confirm, "asked": len(questions),
           "questions": questions}
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(t0))
    base = out / f"{stamp}_{label}_r{n}"
    if task == "calc":
        after = calc_tree()
        Path(f"{base}.calc-before.txt").write_text(pre["before_tree"])
        Path(f"{base}.calc-after.txt").write_text(after)
        shown = calc_display(after)
        rec["oracle"] = {"kind": "calculator-ax-tree display", "before": calc_display(pre["before_tree"]),
                         "display": shown, "shows_84": shown == "84"}
        ok = rec["oracle"]["shows_84"]
    else:
        state = dict(page.state)
        rec["oracle"] = {"kind": "drypage-state", "state": state, "ops": list(page.ops)}
        ok = state == FORM_GOAL
        page.close()
        chrome.terminate()
    rec["oracle_ok"] = ok
    rec["env"] = env["checks"]
    rec["ok"], rec["valid"] = outcome(rec["ending"], ok, pre["reset_ok"], paused)
    rec["agent_claimed_done"] = rec["ending"] == "done"
    with open(f"{base}.events.jsonl", "w") as f:
        for e in events:  # a question's picture of the user's window is not written to disk
            kept = {k: v for k, v in e.items() if k != "preview"} if isinstance(e, dict) else e
            f.write(json.dumps(kept, ensure_ascii=False) + "\n")
    if TASK_RUNS.exists():  # the fast agent's own record of why it went back to the cloud
        for p in set(TASK_RUNS.glob("*")) - runs_before:
            if p.is_file():
                shutil.copy(p, f"{base}.task-run{p.suffix}")
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=TASKS, required=True)
    ap.add_argument("--agent", choices=["default", "default:anthropic", "fast"], required=True)
    ap.add_argument("--runs", type=int, default=3, help="warm runs after the cold one")
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--out", required=True)
    ap.add_argument("--diag", action="store_true", help="log pause-check decisions and all input events")
    ap.add_argument("--confirm", choices=CONFIRM, default="allow",
                    help="answer the bridge's questions: allow (default), skip, or off (bridge started with --no-confirm)")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    label = f"{a.agent}-{a.task}"
    scratch = tempfile.mkdtemp(prefix="qa-live-")
    bridge = Bridge(out, label, a.diag, a.confirm)
    try:
        for i in range(a.runs + 1):
            rec = run_once(bridge, a.task, i, out, label, scratch, a.timeout, a.confirm)
            rec.update(label=label, agent=a.agent, model=os.environ.get("OPENSKYDIVE_MODEL"))
            with open(out / "runs.jsonl", "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(json.dumps({k: rec[k] for k in ("label", "run", "wall_s", "ending", "ok", "valid", "paused", "asked")}), flush=True)
            time.sleep(3)
    finally:
        bridge.close()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
