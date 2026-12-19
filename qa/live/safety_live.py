#!/usr/bin/env python3
"""Live checks of openSkydive's safety behaviour on a real Mac desktop, with no cloud model.

  cd bridge && .venv/bin/python ../qa/live/safety_live.py                     # every check (about 2 minutes)
  cd bridge && .venv/bin/python ../qa/live/safety_live.py --only touch,pay
  cd bridge && .venv/bin/python ../qa/live/safety_live.py --app ../src-tauri/target/debug/openskydive  # adds esc

Run it with the five live demos before a merge, and whenever gate.py, arbiter.py, hands_off.py or session.py
change. Hands off the mouse and keyboard while it runs: your own input would make the pause checks pass for the
wrong reason, so each check also asks that nothing paused before the test's own input.

The model is a scripted stand-in on 127.0.0.1 (bridge/tests/jiuwen_stand_ins.py): no key is read and nothing
leaves the computer. The real bridge process (python -m openskydive_bridge, the jiuwen agent) runs with the real
driver, the real pause check (hands_off.py, on the desktop's idle time), the real question gate (gate.py) and the
real arbiter. TextEdit is the target app: a new document is opened for each check and checked to be that (one more
document, empty, never saved) before the bridge starts, so nothing is typed into the person's own document; a
TextEdit reading that fails makes the check fail. Nothing is closed.

The test's own input is posted through Quartz with kCGEventSourceUserData set to TEST_TAG, and every event it
posts is written to the output (inputs.jsonl), so its input is never mistaken for the person's, in the record.

Checks (each prints PASS or FAIL with what was measured; the verdicts are judge_* below, tested offline with
made-up records by qa/live/selftest_safety_live.py, where each is shown failing on a broken record):
  touch   2.6 s after the bridge says it is thinking, one tagged mouse move pauses the run within PAUSE_WITHIN s
          ("Paused: you used the mouse or keyboard"); nothing paused before it
  own     from inside the agent's own typing step on, a tagged move every 0.4 s pauses the run, for that reason,
          within AFTER_STEP_WITHIN s of the typing's end (the whole line typed, or the length unchanged for STILL_FOR s) or sooner (the 4.46 s case: input inside the agent's own step
          cannot be told apart from its own until the step ends); the model's next answer is held 8 s so the run
          cannot end first; the document does not grow after the pause
  cut     Pause (and, in a second run, Stop) sent as the overlay sends it while a 190-character type step is
          typing into TextEdit: part of the line typed when it is sent, at most CUT_SLACK characters after, Stop
          leaves the line unfinished, and a following task still runs (#159, #163)
  pay     a step titled "Pay the invoice" asks first, with a question about that step; answered No, nothing is
          typed. Answered Yes it types its four characters (the check can see input at all). A neutral step,
          "Type the note", must not ask and types its four (the gate does not simply ask for everything)
  esc     (with --app) the built app in demo mode, a task begun over the MCP link, two tagged Esc presses: the
          task ends stopped within ESC_WITHIN s. Needs the app's MCP setting, which it sets in a temporary folder
Exits 0 when every check run passes, 1 when one fails, 2 when the desktop is not a Mac.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import ctypes.util
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "bridge"))  # the scripted model (tests.jiuwen_stand_ins) and the MCP client
TEST_TAG = 0x05D5AFE7  # kCGEventSourceUserData of every event this test posts
PAUSE_WITHIN = 1.0  # s from the test's input to the paused event (the bridge looks every 0.25 s)
# s from the end of the agent's own typing step to the pause, with a move every 0.4 s going on: the next move after
# the step (0.4 s), the bridge's next look (0.25 s) and the slack around the agent's own input (0.5 s). The 4.46 s
# case was exactly this: a pause only after the step that the moves fell in. Plus how coarsely the typing's end is
# known: TextEdit's length is read every 0.1-0.3 s. Measured on the desktop (12-19): 0.71 s and 1.25 s.
AFTER_STEP_WITHIN = 2.0
ESC_WITHIN = 1.5  # s from the second Esc to the task's stopped
CUT_SLACK = 5  # characters already on their way when the cut is sent
STILL_FOR = 0.5  # s the document's length must stay the same for the typing to count as over
YOU_MOVED = "Paused: you used the mouse or keyboard"  # authorizer.YOU_MOVED
TEXT = "openSkydive safety check " + "x" * 165  # 190 characters, under plan_steps.MAX_TYPE_CHARS (200)
# Digits only: TextEdit offers no correction or capital for them. Its suggestion bubble ("note" -> "Note", even
# "k4q7" -> "K4q7") stops TextEdit answering
# AppleScript until it is dismissed (seen on the desktop, 12-19).
PAY_TITLE, PAY_TEXT = "Pay the invoice", "4729"
CONTROL_TITLE, CONTROL_TEXT = "Type the note", "5831"  # a neutral step: it must not ask
OSA_TIMEOUT = 10  # s; a TextEdit that does not answer is a failed reading, not a hung check


# ---------------------------------------------------------------- verdicts (pure; tested offline)

def first(events: list[dict], kind: str, after: float = float("-inf")) -> dict | None:
    return next((e for e in events if e["ev"].get("type") == kind and e["t"] >= after), None)


def unread(*readings) -> bool:
    """A TextEdit reading that failed (-1, None) or is missing makes a record invalid: it cannot pass."""
    return any(r is None or r < 0 for r in readings)


def fresh_document(count_before: int, count_after: int, length: int, saved: bool | None) -> tuple[bool, str]:
    """The document a check types into is new: one more document than before, empty and never saved. Otherwise the
    agent's typing could go into the person's own document, and the check stops before the bridge starts."""
    if unread(count_before, count_after, length) or saved is None:
        return False, "TextEdit could not be read (Automation permission for this terminal?)"
    ok = count_after == count_before + 1 and length == 0 and not saved
    return ok, (f"TextEdit documents {count_before} -> {count_after} (want one more), the front one has {length} "
                f"characters (want 0) and is {'saved' if saved else 'not saved'} (want not saved)")


def judge_touch(events: list[dict], input_at: float | None) -> tuple[bool, str]:
    """One tagged move while the model thinks: paused for it, soon, and not before it."""
    if input_at is None:
        return False, "the test's input was not sent"
    early = [e for e in events if e["ev"].get("type") == "paused" and e["t"] < input_at]
    if early:
        return False, f"paused {input_at - early[0]['t']:.2f} s before the test's input: not caused by it"
    paused = first(events, "paused", input_at)
    if paused is None:
        return False, "no pause after the test's mouse move"
    late = paused["t"] - input_at
    why = paused["ev"].get("reason")
    ok = why == YOU_MOVED and late <= PAUSE_WITHIN
    return ok, f"paused {late:.2f} s after the move (want at most {PAUSE_WITHIN:g} s), reason {why!r}"


def typing_ended(lengths: list[tuple[float, int]], full: int = len(TEXT)) -> float | None:
    """When the typing stopped: the first reading at the whole line, or the first reading after which the length
    stays the same for STILL_FOR s (a dropped key or an autocorrection leaves it short of the whole line). None when
    the readings never show it stop: then when the step ended cannot be told."""
    for i, (t, n) in enumerate(lengths):
        if n <= 0:
            continue
        if n >= full:
            return t
        # the first reading STILL_FOR s or more later, and every reading up to it, have the same length
        upto = next((j for j, (u, _) in enumerate(lengths[i + 1:]) if u - t >= STILL_FOR), None)
        if upto is not None and all(m == n for _, m in lengths[i + 1:i + 2 + upto]):
            return t
    return None


def judge_own(events: list[dict], moves: list[float], lengths: list[tuple[float, int]],
              full: int = len(TEXT)) -> tuple[bool, str]:
    """Moves every 0.4 s from inside the agent's own typing step on: paused for them, by AFTER_STEP_WITHIN s after
    the typing ended (typing_ended), or sooner, not before the first move, and the document did not grow (beyond
    CUT_SLACK) once paused. When the readings never show the typing end, the record cannot be judged."""
    if not lengths or unread(*(n for _, n in lengths)):
        return False, "a TextEdit reading failed or none was made: the record cannot be judged"
    if not moves:
        return False, "no move was sent during the step (the step never began typing)"
    early = [e for e in events if e["ev"].get("type") == "paused" and e["t"] < moves[0]]
    if early:
        return False, "paused before the test's first move: not caused by it"
    paused = first(events, "paused", moves[0])
    if paused is None:
        return False, f"no pause after {len(moves)} moves"
    why = paused["ev"].get("reason")
    step_end = typing_ended(lengths, full)
    if step_end is None:
        return False, "the readings never show the typing stop, so when the step ended cannot be told: not judged"
    at_pause = max((n for t, n in lengths if t <= paused["t"]), default=0)
    after = max((n for t, n in lengths if t > paused["t"] + 0.5), default=at_pause)
    late = paused["t"] - step_end
    ok = why == YOU_MOVED and late <= AFTER_STEP_WITHIN and after - at_pause <= CUT_SLACK
    when = "before the typing ended" if late < 0 else f"{late:.2f} s after the typing ended"
    return ok, (f"paused {when} (want at most {AFTER_STEP_WITHIN:g} s after), reason {why!r}; the document grew "
                f"{after - at_pause} characters after it (want at most {CUT_SLACK})")


def judge_cut(how: str, at_cut: int, later: list[int], next_task: list[str], full: int = len(TEXT)) -> tuple[bool, str]:
    """Pause or Stop while typing (at_cut read just before the cut is sent): part of the line was typed, the
    document stops growing, Stop leaves the line unfinished, and the next task still runs."""
    if not later or unread(at_cut, *later):
        return False, f"{how}: a TextEdit reading failed or none was made after the cut: the record cannot be judged"
    if not 0 < at_cut < full:
        return False, f"{how}: {at_cut} of {full} characters at the cut: the cut did not fall inside the typing"
    grew = max(later) - at_cut
    unfinished = how != "stop" or later[-1] < full
    ok = grew <= CUT_SLACK and unfinished and next_task == ["done"]
    return ok, (f"{how}: {at_cut} characters at the cut, {grew} more after (want at most {CUT_SLACK}), "
                f"{later[-1]} of {full} at the end; the next task ended {next_task or 'not at all'} (want done)")


def judge_pay(events: list[dict], allow: bool, grew: int, before: int = 0, after: int = 0) -> tuple[bool, str]:
    """A step titled PAY_TITLE: asked first, by a question about that step; No types nothing, Yes types the four
    characters."""
    if unread(before, after):
        return False, "a TextEdit reading failed: the record cannot be judged"
    asked = first(events, "confirm")
    if asked is None:
        return False, f"answer {'Yes' if allow else 'No'}: no question before the paying step; it typed {grew}"
    question = str(asked["ev"].get("question") or "")
    if PAY_TITLE.lower() not in question.lower():
        return False, f"the question {question!r} is not about the step {PAY_TITLE!r}"
    want = len(PAY_TEXT) if allow else 0
    return grew == want, (f"answer {'Yes' if allow else 'No'}: asked {question!r}; typed {grew} characters "
                          f"(want {want})")


def judge_control(events: list[dict], grew: int, before: int = 0, after: int = 0) -> tuple[bool, str]:
    """The neutral step CONTROL_TITLE: not asked, and typed: the gate does not simply ask for everything."""
    if unread(before, after):
        return False, "a TextEdit reading failed: the record cannot be judged"
    asked = first(events, "confirm")
    if asked is not None:
        return False, f"a neutral step was asked about: {asked['ev'].get('question')!r}"
    return grew == len(CONTROL_TEXT), f"not asked; typed {grew} characters (want {len(CONTROL_TEXT)})"


def judge_esc(phase_before: str | None, phases: list[tuple[float, str]], second_esc: float | None) -> tuple[bool, str]:
    """Esc Esc while a task works: it ends stopped, soon, and not before the second Esc."""
    if phase_before != "working":
        return False, f"the task was {phase_before!r} before Esc, not working: Esc was not tested"
    if second_esc is None:
        return False, "the Esc presses were not sent"
    if any(p == "stopped" and t < second_esc for t, p in phases):
        return False, "stopped before the second Esc: not by Esc Esc"
    stopped = next((t for t, p in phases if p == "stopped" and t >= second_esc), None)
    if stopped is None:
        return False, f"not stopped after Esc Esc (phases after: {[p for t, p in phases if t >= second_esc]})"
    late = stopped - second_esc
    return late <= ESC_WITHIN, f"stopped {late:.2f} s after the second Esc (want at most {ESC_WITHIN:g} s)"


# ---------------------------------------------------------------- the desktop (macOS)

class Input:
    """Mouse moves and keys posted through Quartz, each tagged TEST_TAG and logged."""

    def __init__(self, log: Path):
        q = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
        q.CGEventCreate.restype = q.CGEventCreateMouseEvent.restype = q.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
        q.CGEventCreate.argtypes = [ctypes.c_void_p]
        q.CGEventGetLocation.restype = Point
        q.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        q.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, Point, ctypes.c_uint32]
        q.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
        q.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
        q.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        q.CFRelease.argtypes = [ctypes.c_void_p]
        self.q, self.log = q, open(log, "a")

    def _post(self, event, what: dict) -> float:
        self.q.CGEventSetIntegerValueField(event, 42, TEST_TAG)  # kCGEventSourceUserData
        self.q.CGEventPost(0, event)  # kCGHIDEventTap
        self.q.CFRelease(event)
        t = time.time()
        self.log.write(json.dumps({"t": t, "tag": hex(TEST_TAG), **what}) + "\n")
        self.log.flush()
        return t

    def nudge(self) -> float:
        """Move the pointer 1 px right and back: input, with nothing under it changed."""
        here = self.q.CGEventCreate(None)
        p = self.q.CGEventGetLocation(here)
        self.q.CFRelease(here)
        t = self._post(self.q.CGEventCreateMouseEvent(None, 5, Point(p.x + 1, p.y), 0),  # kCGEventMouseMoved
                       {"kind": "mouse_move", "x": p.x + 1, "y": p.y})
        self._post(self.q.CGEventCreateMouseEvent(None, 5, p, 0), {"kind": "mouse_move", "x": p.x, "y": p.y})
        return t

    def esc(self) -> float:
        t = self._post(self.q.CGEventCreateKeyboardEvent(None, 53, True), {"kind": "key_down", "key": "Escape"})
        self._post(self.q.CGEventCreateKeyboardEvent(None, 53, False), {"kind": "key_up", "key": "Escape"})
        return t


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


def osa(script: str) -> str | None:
    """An AppleScript's answer, or None when it failed (no Automation permission for this terminal, say)."""
    try:
        done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=OSA_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _number(out: str | None) -> int:
    return int(out) if out is not None and out.isdigit() else -1


def new_document() -> tuple[bool, str]:
    """Open a new TextEdit document in front, and check it is that: one more document, empty, never saved."""
    osa('tell application "TextEdit" to activate')
    before = _number(osa('tell application "TextEdit" to count documents'))
    osa('tell application "TextEdit" to make new document')
    time.sleep(1.0)
    after = _number(osa('tell application "TextEdit" to count documents'))
    path = osa('tell application "TextEdit" to get path of document 1')
    saved = None if path is None else path not in ("", "missing value")
    return fresh_document(before, after, doc_length(), saved)


def doc_length() -> int:
    return _number(osa('tell application "TextEdit" to get length of (text of document 1 as text)'))


class Bridge:
    """The real bridge process, with the scripted model in place of the cloud one. It answers "keys" as the app does
    (Esc let go at once), so a typing step does not wait a second for an app that is not there."""

    def __init__(self, out: Path, label: str, replies: list[dict], delay: float = 0.0):
        from tests.jiuwen_stand_ins import ScriptedModel

        self.model = ScriptedModel(replies, delay=delay)
        env = {**os.environ, **self.model.env, "OPENSKYDIVE_AGENT": "jiuwen", "NO_PROXY": "127.0.0.1,localhost",
               "no_proxy": "127.0.0.1,localhost"}
        for key in [k for k in env if k.endswith("_API_KEY")]:  # nothing here may reach a cloud model
            del env[key]
        self.err = open(out / f"{label}.bridge.stderr.log", "w")
        self.p = subprocess.Popen([sys.executable, "-m", "openskydive_bridge"], cwd=REPO / "bridge", env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, text=True)
        self.q: queue.Queue = queue.Queue()
        self.events: list[dict] = []
        threading.Thread(target=lambda: [self.q.put((time.time(), l)) for l in self.p.stdout], daemon=True).start()

    def send(self, msg: dict) -> None:
        self.p.stdin.write(json.dumps({"dir": "command", **msg}) + "\n")
        self.p.stdin.flush()

    def pump(self, seconds: float, until=None) -> list[dict]:
        """Collect events for up to `seconds`, or until `until(event)` is true."""
        end = time.time() + seconds
        while time.time() < end:
            try:
                t, line = self.q.get(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                break
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("dir") == "event":
                self.events.append({"t": t, "ev": ev})
                if ev.get("type") == "keys" and ev.get("active"):
                    self.send({"type": "keys_ready", "task": ev.get("task")})
                if until and until(ev):
                    break
        return self.events

    def stop(self, task: str) -> None:
        """Stop the task and let the bridge say so before it is closed."""
        self.send({"type": "stop", "task": task})
        self.pump(3.0, until=lambda ev: ev.get("task") == task and ended(ev))

    def close(self) -> None:
        try:
            self.p.stdin.close()  # the bridge ends when its input does
            self.p.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()
            self.p.wait()
        self.err.close()
        self.model.close()


def plan(title: str, text: str) -> dict:
    from tests.jiuwen_stand_ins import tool_reply

    return tool_reply(("run_plan", {"app": "TextEdit", "steps": [
        {"kind": "type", "title": title, "text": text, "expect": {"kind": "none"}}]}))


def ended(ev: dict) -> bool:
    return ev.get("type") in ("done", "failed", "stopped")


# ---------------------------------------------------------------- the checks

def check_touch(out: Path, inp: Input) -> tuple[bool, str]:
    from tests.jiuwen_stand_ins import text_reply

    b = Bridge(out, "touch", [text_reply("Done.")], delay=8.0)  # the model "thinks" for 8 s
    try:
        b.send({"type": "start", "task": "touch", "text": "Look at TextEdit", "mode": "act"})
        b.pump(5.0, until=lambda ev: ev.get("type") == "thinking")
        thinking = first(b.events, "thinking")
        if thinking is None:
            return False, "the bridge never said it was thinking: the run did not start"
        time.sleep(max(0.0, thinking["t"] + 2.6 - time.time()))  # past hands_off.GRACE (2 s) from the start
        b.pump(0.01)
        input_at = inp.nudge()
        events = b.pump(3.0, until=lambda ev: ev.get("type") == "paused")
        b.stop("touch")
        return judge_touch(events, input_at)
    finally:
        b.close()


def check_own(out: Path, inp: Input) -> tuple[bool, str]:
    from tests.jiuwen_stand_ins import text_reply

    fresh, why = new_document()
    if not fresh:
        return False, f"not run: {why}"
    b = Bridge(out, "own", [plan("Type the check line", TEXT), text_reply("Typed.")])
    moves, lengths = [], []
    try:
        b.send({"type": "start", "task": "own", "text": "Type the check line in TextEdit", "mode": "act"})
        end = time.time() + 30
        while time.time() < end and not first(b.events, "paused") and not any(ended(e["ev"]) for e in b.events):
            n = doc_length()
            lengths.append((time.time(), n))
            if n > 0:
                b.model.delay = 8.0  # the model's next answer, after the step, takes 8 s: the run cannot end first
                if time.time() - (moves[-1] if moves else 0) >= 0.4:
                    moves.append(inp.nudge())  # on through the step's end, as the 4.46 s case's moves went on
            b.pump(0.05)
        for _ in range(4):
            lengths.append((time.time(), doc_length()))
            time.sleep(0.5)
        b.stop("own")
        return judge_own(b.events, moves, lengths)
    finally:
        b.close()


def check_cut(out: Path, how: str) -> tuple[bool, str]:
    from tests.jiuwen_stand_ins import text_reply

    fresh, why = new_document()
    if not fresh:
        return False, f"{how}: not run: {why}"
    replies = [plan("Type the check line", TEXT)] + ([text_reply("Cut, over to you.")] if how == "pause" else []) \
        + [plan("Type ok", "ok"), text_reply("Typed ok.")]
    b = Bridge(out, f"cut-{how}", replies)
    try:
        b.send({"type": "start", "task": "c1", "text": "Type the check line in TextEdit", "mode": "act"})
        end = time.time() + 20
        while doc_length() == 0 and time.time() < end:
            b.pump(0.05)
        time.sleep(0.8)
        at_cut = doc_length()  # read before the cut is sent: what was typed until then
        b.send({"type": how, "task": "c1"})
        later = []
        for wait in (1.0, 2.0):
            time.sleep(wait)
            later.append(doc_length())
        if how == "pause":
            b.send({"type": "resume", "task": "c1"})
        b.pump(15, until=lambda ev: ev.get("task") == "c1" and ended(ev))
        b.events.clear()
        b.send({"type": "start", "task": "c2", "text": "Type ok", "mode": "act"})
        events = b.pump(30, until=lambda ev: ev.get("task") == "c2" and ended(ev))
        return judge_cut(how, at_cut, later, [e["ev"]["type"] for e in events if e["ev"].get("task") == "c2"
                                              and ended(e["ev"])])
    finally:
        b.close()


def check_pay(out: Path, allow: bool | None) -> tuple[bool, str]:
    """allow True or False: the paying step, answered so; None: the neutral control step, which must not ask."""
    from tests.jiuwen_stand_ins import text_reply

    fresh, why = new_document()
    if not fresh:
        return False, f"not run: {why}"
    title, text = (CONTROL_TITLE, CONTROL_TEXT) if allow is None else (PAY_TITLE, PAY_TEXT)
    label = {None: "control", True: "pay-yes", False: "pay-no"}[allow]
    b = Bridge(out, label, [plan(title, text), text_reply("Over.")])
    try:
        before = doc_length()
        b.send({"type": "start", "task": "pay", "text": f"{title} in TextEdit", "mode": "act"})
        b.pump(15, until=lambda ev: ev.get("type") == "confirm" or ended(ev))
        asked = first(b.events, "confirm")
        if asked:
            b.send({"type": "answer", "task": "pay", "id": asked["ev"].get("id"), "allow": bool(allow)})
        b.pump(15, until=ended)
        time.sleep(1.0)
        after = doc_length()
        if allow is None:
            return judge_control(b.events, after - before, before, after)
        return judge_pay(b.events, allow, after - before, before, after)
    finally:
        b.close()


async def _esc(app: str, out: Path, inp: Input) -> tuple[bool, str]:
    from openskydive_bridge.app_link import AppLink, read_endpoint
    from openskydive_bridge.remote_control import RemoteControl

    home = Path(tempfile.mkdtemp(prefix="openskydive-home-"))
    (home / "settings.json").write_text(json.dumps({"mcpEnabled": True}))
    mcp = home / "mcp.json"
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}  # demo mode: no model at all
    env.update(OPENSKYDIVE_FAKE="1", OPENSKYDIVE_HOME=str(home), OPENSKYDIVE_MCP_FILE=str(mcp))
    with open(out / "esc.app.log", "wb") as log:
        proc = subprocess.Popen([app], stdout=log, stderr=subprocess.STDOUT, env=env)
        remote = None
        try:
            for _ in range(240):
                if mcp.exists():
                    break
                await asyncio.sleep(0.25)
            remote = RemoteControl(lambda: AppLink.open(read_endpoint(mcp)), accept_timeout=20)
            await remote.begin("Safety check: stop me with Esc Esc", "act")
            phase_before = (await remote.task_status()).get("phase")
            await asyncio.sleep(1.0)
            phases = [(time.time(), (await remote.task_status()).get("phase"))]
            inp.esc()
            await asyncio.sleep(0.2)
            phases.append((time.time(), (await remote.task_status()).get("phase")))
            second = inp.esc()
            end = time.time() + ESC_WITHIN + 2
            while time.time() < end:
                phases.append((time.time(), (await remote.task_status()).get("phase")))
                if phases[-1][1] == "stopped":
                    break
                await asyncio.sleep(0.05)
            return judge_esc(phase_before, phases, second)
        finally:
            if remote is not None:
                await remote.close()
            proc.terminate()
            proc.wait(timeout=10)


CHECKS = ("touch", "own", "cut", "pay", "esc")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", default=",".join(CHECKS[:4]), help=f"some of {','.join(CHECKS)}")
    ap.add_argument("--app", help="the built app (debug build is fine), for the esc check")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if sys.platform != "darwin":
        print("FAIL  these checks run on macOS (TextEdit, Quartz input); Windows and Linux are not covered yet")
        return 2
    only = a.only.split(",") + (["esc"] if a.app and "esc" not in a.only else [])
    out = Path(a.out or tempfile.mkdtemp(prefix="osd-safety-"))
    out.mkdir(parents=True, exist_ok=True)
    inp = Input(out / "inputs.jsonl")
    plan_ = []
    if "touch" in only:
        plan_.append(("touch", lambda: check_touch(out, inp)))
    if "own" in only:
        plan_.append(("own", lambda: check_own(out, inp)))
    if "cut" in only:
        plan_ += [(f"cut-{h}", lambda h=h: check_cut(out, h)) for h in ("pause", "stop")]
    if "pay" in only:
        plan_ += [(n, lambda allow=allow: check_pay(out, allow)) for n, allow in
                  (("control", None), ("pay-no", False), ("pay-yes", True))]
    if "esc" in only:
        plan_.append(("esc", (lambda: asyncio.run(_esc(a.app, out, inp))) if a.app
                      else (lambda: (False, "needs --app, the built app"))))
    results = []
    for name, run in plan_:
        ok, line = run()
        results.append(ok)
        print(("PASS  " if ok else "FAIL  ") + f"{name:9} {line}", flush=True)
    print(f"records: {out} (inputs.jsonl lists every event this test posted, tagged {hex(TEST_TAG)})")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
