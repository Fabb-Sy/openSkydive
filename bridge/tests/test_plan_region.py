"""run_plan's region_change check: pixels around the step's point, before and after, through the same path."""

import asyncio
from io import BytesIO

from PIL import Image

from openskydive_bridge.plan_runner import HELD, PlanRun
from openskydive_bridge.window_frames import Frame

from .test_plan_runner import Calculator, instant, plan, press

HANG = object()  # a picture source that never answers
FAST = {"tree_text": 0.05, "screen_change": 0.05, "region_change": 0.05, "none": 0.0}


def tap(x=40, y=30, title="Tap the star", **extra) -> dict:
    return {"kind": "click", "title": title, "at": [x, y], "expect": {"kind": "region_change"}, **extra}


class Canvas(Calculator):
    """Calculator plus a drawing: a click at a point paints the pixels there (unless stuck)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.painted: list[tuple[int, int]] = []
        self.held_once = False

    async def act(self, title, code, *, risky=False, ready=None):
        if self.held_once:
            self.held_once = False
            self.log.append(("held", code))
            return HELD
        reply = await super().act(title, code, risky=risky, ready=ready)
        if ".click(at=(" in code and not self.stuck and not isinstance(reply, str) and reply.ok:
            x, y = code.split("at=(")[1].split(")")[0].split(", ")
            self.painted.append((int(float(x)), int(float(y))))
        return reply


class Pictures:
    """The driver's window pictures of the Canvas, recorded in the same log."""

    def __init__(self, canvas: Canvas, answers: list | None = None):
        self.canvas = canvas
        self.answers = answers  # what to answer instead, in order (a reason text, or None for a picture)

    async def latest(self, app):
        self.canvas.log.append(("picture", app))
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            if answer is HANG:
                await asyncio.Event().wait()
            if answer is not None:
                return answer
        image = Image.new("RGB", (200, 120), (255, 255, 255))
        for x, y in self.canvas.painted:
            image.paste((0, 0, 0), (x - 8, y - 8, x + 8, y + 8))
        out = BytesIO()
        image.save(out, "PNG")
        return Frame(out.getvalue(), 200, 120, 0.0, on_screen=True)


def runner(canvas, answers=None, **kwargs) -> PlanRun:
    return PlanRun(canvas, sleep=instant, timeouts=FAST, frames=Pictures(canvas, answers), **kwargs)


def kinds(log) -> list[str]:
    return [kind for kind, _ in log]


async def test_a_change_around_the_point_passes_and_the_tree_is_read_after_it():
    canvas = Canvas()
    outcome = await runner(canvas)(plan(tap(), tap(120, 60, "Tap the next star")))
    assert outcome.complete, outcome.text
    # Read before the plan, list windows; per step: asked (act), picture after the yes, the step, picture
    # (changed), tree read.
    assert kinds(canvas.log) == ["read", "list", "act", "picture", "picture", "read",
                                 "act", "picture", "picture", "read"]
    assert [r["result"] for r in outcome.records] == ["ok", "ok"]
    assert "pixels around (40, 30) changed" in outcome.text


async def test_no_change_says_it_may_not_have_taken_effect_and_the_later_steps_do_not_run():
    canvas = Canvas(stuck=True)
    outcome = await runner(canvas)(plan(tap(), tap(120, 60, "Tap the next star")))
    assert not outcome.complete
    assert "1. Tap the star -> ran, but the pixels around (40, 30) did not change within" in outcome.text
    assert "it may not have taken effect" in outcome.text and "check failed" not in outcome.text
    assert "Steps after 1 were not run" in outcome.text and outcome.records[0]["result"] == "unchanged"
    assert kinds(canvas.log).count("act") == 1


async def test_without_a_picture_before_the_step_it_does_not_run():
    canvas = Canvas()
    outcome = await runner(canvas, answers=["Not run: Paint is not shared in Private mode."])(plan(tap()))
    assert canvas.painted == [] and kinds(canvas.log)[-2:] == ["act", "picture"]
    assert "needs a picture of the window" in outcome.text and outcome.records[0]["result"] == "no picture"
    outcome = await PlanRun(Canvas(), sleep=instant, timeouts=FAST)(plan(tap()))  # no picture source at all
    assert "pictures of the window are not available here" in outcome.text and not outcome.complete


async def test_without_a_picture_after_the_step_it_cannot_tell_and_says_not_to_repeat_it():
    canvas = Canvas()
    outcome = await runner(canvas, answers=[None, "the driver gave no picture of the app's window"])(plan(tap()))
    assert not outcome.complete and "no picture to check against" in outcome.text
    assert "1. Tap the star -> ran; whether it took effect cannot be told" in outcome.text
    assert "Do not repeat this step" in outcome.text and "check failed" not in outcome.text
    assert outcome.records[0]["result"] == "cannot tell"


async def test_the_picture_before_is_taken_after_the_yes_and_not_at_all_on_a_no():
    canvas = Canvas(refuse={"Tap the star": "Not run: the user chose Skip."})
    outcome = await runner(canvas)(plan(tap()))
    assert "picture" not in kinds(canvas.log) and not outcome.complete


async def test_a_dialog_after_the_change_ends_the_plan_as_for_any_check():
    canvas = Canvas()

    def blocked(desktop):
        desktop.blocked = "Blocked by: 1\n"

    original = canvas.act

    async def act(title, code, *, risky=False, ready=None):
        reply = await original(title, code, risky=risky, ready=ready)
        blocked(canvas)
        return reply

    canvas.act = act
    outcome = await runner(canvas)(plan(tap(), tap(120, 60, "Tap the next star")))
    assert not outcome.complete and "which this step did not expect" in outcome.text
    assert kinds(canvas.log).count("act") == 1


async def test_a_step_held_while_asked_about_takes_its_picture_again():
    canvas = Canvas()
    canvas.held_once = True
    outcome = await runner(canvas)(plan(tap()))
    assert outcome.complete, outcome.text
    assert kinds(canvas.log)[2:] == ["held", "act", "picture", "picture", "read"]


async def test_a_point_outside_the_picture_is_not_clicked():
    canvas = Canvas()
    outcome = await runner(canvas)(plan(tap(500, 30)))
    assert not outcome.complete and "outside the window's picture" in outcome.text
    assert canvas.painted == [] and outcome.records[0]["result"] == "outside"


async def test_tree_checks_are_unchanged_by_a_picture_source():
    canvas = Canvas()
    outcome = await runner(canvas)(plan(press(9, "7", shows="7")))
    assert outcome.complete and "picture" not in kinds(canvas.log)


# Review 4, N3: the step ran, so a read after it that raises or never answers is "cannot tell", told as
# such: the model hears that it ran and must not repeat it, and the plan ends.

async def test_a_picture_after_the_step_that_raises_cannot_tell_and_says_it_ran():
    canvas = Canvas()
    outcome = await runner(canvas, answers=[None, ConnectionError("gone")])(plan(tap(), tap(120, 60, "Next")))
    assert "1. Tap the star -> ran; whether it took effect cannot be told" in outcome.text
    assert "could not be read (ConnectionError)" in outcome.text and "Do not repeat this step" in outcome.text
    assert outcome.records[0]["result"] == "cannot tell" and kinds(canvas.log).count("act") == 1
    assert canvas.painted == [(40, 30)] and not outcome.complete


async def test_a_picture_after_the_step_that_never_comes_cannot_tell_and_says_it_ran():
    canvas = Canvas()
    run = PlanRun(canvas, sleep=instant, timeouts={**FAST, "region_read": 0.05}, frames=Pictures(canvas, [None, HANG]))
    outcome = await asyncio.wait_for(run(plan(tap(), tap(120, 60, "Next"))), 5)
    assert "1. Tap the star -> ran; whether it took effect cannot be told: the picture after it did not come in " \
           "time" in outcome.text and "Do not repeat this step" in outcome.text
    assert outcome.records[0]["result"] == "cannot tell" and kinds(canvas.log).count("act") == 1
