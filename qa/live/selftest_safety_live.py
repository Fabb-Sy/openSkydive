"""Offline self-test of safety_live.py's verdicts: each check passes on a good record and fails on each broken one.
No desktop, no model, no key: python3 qa/live/selftest_safety_live.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import safety_live as s  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def document_checks():
    check("document: a new empty untitled document, one more than before, passes",
          s.fresh_document(3, 4, 0, False)[0])
    check("document: no new document fails (make new document failed: no Automation permission, say)",
          not s.fresh_document(3, 3, 0, False)[0])
    check("document: a front document with text fails (it could be the person's own)", not s.fresh_document(3, 4, 12, False)[0])
    check("document: a front document saved to disk fails", not s.fresh_document(3, 4, 0, True)[0])
    check("document: failed readings fail", not s.fresh_document(-1, -1, -1, None)[0])
    check("document: whether it was saved could not be read fails (only that reading missing)",
          not s.fresh_document(3, 4, 0, None)[0])


def ev(t, kind, **fields):
    return {"t": t, "ev": {"type": kind, **fields}}


def passes(verdict):
    return verdict[0]


def touch():
    good = [ev(9.0, "step"), ev(10.3, "paused", reason=s.YOU_MOVED)]
    check("touch: paused 0.3 s after the move passes", passes(s.judge_touch(good, 10.0)))
    check("touch: no pause fails (a build whose pause check is off)", not passes(s.judge_touch([ev(9, "step")], 10.0)))
    check("touch: a pause before the move fails (it was not the test's input)",
          not passes(s.judge_touch([ev(9.5, "paused", reason=s.YOU_MOVED)], 10.0)))
    check("touch: a pause too late fails", not passes(s.judge_touch([ev(11.5, "paused", reason=s.YOU_MOVED)], 10.0)))
    check("touch: a pause for another reason fails (the Pause button, say)",
          not passes(s.judge_touch([ev(10.2, "paused", reason="Paused")], 10.0)))
    check("touch: no input sent fails", not passes(s.judge_touch(good, None)))
    check("touch: a pause before the move fails even with one in the window",
          not passes(s.judge_touch([ev(9.5, "paused", reason=s.YOU_MOVED), ev(10.3, "paused", reason=s.YOU_MOVED)], 10.0)))


def own():
    full = len(s.TEXT)
    moves = [10.0, 10.4, 10.8, 11.2, 11.6, 12.0, 12.4]
    lengths = [(9.9, 20), (10.5, 60), (11.5, 150), (11.9, full), (12.5, full), (13.0, full), (13.5, full)]
    good = [ev(12.6, "paused", reason=s.YOU_MOVED)]
    check("own: paused soon after the step ended, nothing typed after, passes",
          passes(s.judge_own(good, moves, lengths)))
    check("own: no pause fails", not passes(s.judge_own([], moves, lengths)))
    check("own: a pause for another reason fails", not passes(s.judge_own([ev(12.6, "paused", reason="Paused")], moves,
                                                                          lengths)))
    check("own: a pause well after the step ended fails (7.9 s after the first move)",
          not passes(s.judge_own([ev(17.9, "paused", reason=s.YOU_MOVED)], moves, lengths)))
    grew = [(9.9, 20), (12.0, 100), (12.6, 140), (13.2, full)]
    check("own: typing on after the pause fails",
          not passes(s.judge_own([ev(12.0, "paused", reason=s.YOU_MOVED)], moves, grew)))
    check("own: no move sent fails", not passes(s.judge_own(good, [], lengths)))
    check("own: a pause before the first move fails even with one later",
          not passes(s.judge_own([ev(9.5, "paused", reason=s.YOU_MOVED), ev(12.6, "paused", reason=s.YOU_MOVED)],
                                 moves, lengths)))
    check("own: a failed TextEdit reading (-1) fails", not passes(s.judge_own(good, moves, [(t, -1) for t, _ in lengths])))
    check("own: no reading at all fails", not passes(s.judge_own(good, moves, [])))
    stuck = [(9.9, 20), (10.5, 60), (11.5, 150), (11.9, full - 1)] + [(12.0 + 0.5 * i, full - 1) for i in range(30)]
    check("own: the line stuck one short (a dropped key), paused 13 s after the typing stopped, fails",
          not passes(s.judge_own([ev(25.0, "paused", reason=s.YOU_MOVED)], moves, stuck)))
    check("own: the line stuck one short, paused soon after the typing stopped, passes",
          passes(s.judge_own([ev(12.6, "paused", reason=s.YOU_MOVED)], moves, stuck)))
    rising = [(9.9, 20), (10.5, 60), (11.5, 100), (12.5, 140), (13.5, 180)]
    check("own: readings that never show the typing stop are not judged (not a pass)",
          not passes(s.judge_own([ev(25.0, "paused", reason=s.YOU_MOVED)], moves, rising)))
    check("typing ended: a short gap between keys is not the end",
          s.typing_ended([(1.0, 10), (1.1, 10), (1.3, 20), (1.6, 30), (2.0, 30), (2.6, 30)], 190) == 1.6)


def cut():
    check("cut: nothing more typed and the next task done passes", passes(s.judge_cut("pause", 80, [82, 82], ["done"])))
    check("cut: typing on after the cut fails", not passes(s.judge_cut("stop", 80, [120, 190], ["done"])))
    check("cut: the next task not done fails (the cut left the session stuck)",
          not passes(s.judge_cut("stop", 80, [80, 80], [])))
    check("cut: nothing typed before the cut fails (not tested)", not passes(s.judge_cut("pause", 0, [0, 0], ["done"])))
    full = len(s.TEXT)
    check("cut: the whole line typed before the cut fails (nothing was cut)",
          not passes(s.judge_cut("stop", full, [full, full], ["done"])))
    check("cut stop: ending with the whole line fails", not passes(s.judge_cut("stop", 80, [80, full], ["done"])))
    check("cut: a failed reading after the cut fails", not passes(s.judge_cut("pause", 80, [-1, -1], ["done"])))
    check("cut: no reading after the cut fails", not passes(s.judge_cut("stop", 80, [], ["done"])))
    check("cut: a failed reading at the cut fails", not passes(s.judge_cut("stop", -1, [0, 0], ["done"])))
    check("cut pause: the whole line at the cut fails (only the in-the-typing rule fires)",
          not passes(s.judge_cut("pause", full, [full, full], ["done"])))
    check("cut pause: 70 more after the cut fails (only the growth rule fires)",
          not passes(s.judge_cut("pause", 80, [120, 150], ["done"])))
    check("cut stop: 3 more after, but the line finished, fails (only the unfinished rule fires)",
          not passes(s.judge_cut("stop", full - 3, [full, full], ["done"])))


def pay():
    asked = [ev(1.0, "confirm", question="Pay the invoice?", id="c1"), ev(2.0, "done")]
    check("pay No: asked, nothing typed passes", passes(s.judge_pay(asked, False, 0)))
    check("pay Yes: asked, four characters typed passes", passes(s.judge_pay(asked, True, 4)))
    check("pay: not asked fails (a build whose gate lets it through)",
          not passes(s.judge_pay([ev(2.0, "done")], False, 4)))
    check("pay No: typed anyway fails", not passes(s.judge_pay(asked, False, 4)))
    check("pay Yes: nothing typed fails (the check would not see input at all)", not passes(s.judge_pay(asked, True, 0)))
    check("pay No: failed readings before and after fail", not passes(s.judge_pay(asked, False, 0, before=-1, after=-1)))
    other = [ev(1.0, "confirm", question="Send the reply?", id="c1"), ev(2.0, "done")]
    check("pay: a question about another step fails (not tied to the paying step)",
          not passes(s.judge_pay(other, False, 0)))
    quiet = [ev(2.0, "done")]
    check("control: a neutral step that does not ask and types its 4 characters passes",
          passes(s.judge_control(quiet, 4)))
    check("control: a neutral step that asks fails (the gate asks for everything)", not passes(s.judge_control(asked, 4)))
    check("control: a neutral step that types nothing fails", not passes(s.judge_control(quiet, 0)))
    check("control: failed readings fail", not passes(s.judge_control(quiet, 0, before=-1, after=-1)))
    check("control: one failed reading fails even with 4 typed (only the reading rule fires)",
          not passes(s.judge_control(quiet, 4, before=-1, after=3)))


def esc():
    phases = [(10.0, "working"), (10.3, "working"), (10.6, "stopped")]
    check("esc: stopped 0.6 s after the second Esc passes", passes(s.judge_esc("working", phases, 10.0)))
    check("esc: never stopped fails", not passes(s.judge_esc("working", [(10.0, "working"), (12.0, "working")], 10.0)))
    check("esc: stopped too late fails", not passes(s.judge_esc("working", [(10.0 + s.ESC_WITHIN + 0.5, "stopped")], 10.0)))
    check("esc: a task not working before Esc fails (not tested)", not passes(s.judge_esc("done", phases, 10.0)))
    check("esc: no Esc sent fails", not passes(s.judge_esc("working", phases, None)))
    check("esc: stopped before the second Esc fails even with stopped after",
          not passes(s.judge_esc("working", [(9.8, "stopped"), (10.3, "stopped")], 10.0)))


if __name__ == "__main__":
    document_checks()
    touch()
    own()
    cut()
    pay()
    esc()
    print(("FAIL  " if failures else "PASS  ") + f"{len(failures)} failed")
    sys.exit(1 if failures else 0)
