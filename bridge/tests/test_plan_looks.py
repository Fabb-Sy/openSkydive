"""run_plan's ``looks`` check: the local eye confirms a state after each step, or the plan goes back to the model.

Speculative steps: the model writes several steps ahead, each with what the screen should then show, in one of
the eye's tested questions. Every step is still asked about on its own (the gate, Private mode, pause, your
hands, a new instruction); the eye only replaces the model's turn that would have checked it.
"""

import time
from io import BytesIO

import pytest
from PIL import Image

from openskydive_bridge.plan_runner import PlanRun
from openskydive_bridge.plan_steps import (
    EXPECT_KINDS,
    LOOKS,
    LOOKS_SECTION,
    TOOL_SCHEMA,
    InvalidStep,
    read_step,
    tool_schema,
)
from openskydive_bridge.window_frames import Frame

from .test_plan_region import Canvas
from .test_plan_runner import instant, plan

FAST = {"tree_text": 0.05, "screen_change": 0.05, "region_change": 0.05, LOOKS: 0.05, "none": 0.0}
ROWS = [(40, 20), (40, 50), (40, 80)]  # the checkbox of each row; its row is the box around it


def tick(row: int, state="ticked", **extra) -> dict:
    x, y = ROWS[row]
    return {"kind": "click", "title": f"Tick row {row + 1}", "at": [x, y],
            "expect": {"kind": LOOKS, "state": state, "box": [x - 30, y - 12, x + 140, y + 12]}, **extra}


class Pictures:
    """Fresh window pictures of the Canvas, taken now (the eye judges only pictures from after the step)."""

    def __init__(self, canvas, answers=None):
        self.canvas, self.answers = canvas, list(answers or [])

    async def latest(self, app):
        self.canvas.log.append(("picture", app))
        if self.answers:
            answer = self.answers.pop(0)
            if answer is not None:
                return answer
        image = Image.new("RGB", (200, 120), (255, 255, 255))
        for x, y in self.canvas.painted:
            image.paste((0, 0, 0), (x - 6, y - 6, x + 6, y + 6))
        out = BytesIO()
        image.save(out, "PNG")
        return Frame(out.getvalue(), 200, 120, time.monotonic(), on_screen=True)


class Eye:
    """Says "ticked" (or pressed, or pending) when the box it is shown has dark pixels: what the Canvas paints."""

    def __init__(self, ready=True, failed=None, wrong=False):
        self._ready, self.failed, self.wrong = ready, failed, wrong
        self.asked: list[str] = []
        self.started = 0

    def ready(self):
        return self._ready

    def start(self):
        self.started += 1

    def answer(self, image, question):
        self.asked.append(question)
        dark = image.convert("L").getextrema()[0] < 100
        p_yes = 0.98 if dark else 0.02
        return 1 - p_yes if self.wrong else p_yes


class Watch:
    def __init__(self, steer_after_acts=None, canvas=None):
        self.canvas, self.after = canvas, steer_after_acts

    def steered(self):
        return self.after is not None and sum(1 for kind, _ in self.canvas.log if kind == "act") >= self.after

    def holds(self):
        return 0


def runner(canvas, eye=None, answers=None, **kwargs) -> PlanRun:
    return PlanRun(canvas, sleep=instant, timeouts=FAST, frames=Pictures(canvas, answers), eye=eye, **kwargs)


def acts(canvas) -> int:
    return sum(1 for kind, _ in canvas.log if kind == "act")


async def run_in_thread(function, *args):
    return function(*args)


def test_looks_is_offered_only_with_an_eye():
    assert LOOKS not in EXPECT_KINDS
    assert LOOKS not in str(TOOL_SCHEMA)
    with_eye = tool_schema(eye=True)
    expect = with_eye["properties"]["steps"]["items"]["properties"]["expect"]
    assert LOOKS in expect["properties"]["kind"]["enum"]
    assert set(expect["properties"]["state"]["enum"]) == {"ticked", "not_ticked", "pending", "not_pending",
                                                          "pressed", "not_pressed"}
    assert tool_schema(eye=False) == TOOL_SCHEMA
    for word in ("ticked", "pending", "pressed", "box", "unread"):
        assert word in LOOKS_SECTION  # "unread" is named as what it cannot tell


async def test_without_an_eye_a_looks_step_is_refused_before_anything_runs():
    canvas = Canvas()
    outcome = await runner(canvas)(plan(tick(0)))
    assert "Not run:" in outcome.text and "expect.kind must be one of" in outcome.text
    assert acts(canvas) == 0 and not outcome.complete


async def test_each_step_is_asked_about_run_and_confirmed_by_the_eye_with_no_model_turn():
    canvas = Canvas()
    eye = Eye()
    outcome = await runner(canvas, eye, run=run_in_thread)(plan(tick(0), tick(1), tick(2)))
    assert outcome.complete, outcome.text
    assert acts(canvas) == 3  # every click went through act (the bridge's authorize), one at a time
    assert len(eye.asked) == 6 and all("打勾" in question for question in eye.asked)  # before and after each
    assert [r["result"] for r in outcome.records] == ["ok", "ok", "ok"]
    assert all(r["expect"] == LOOKS and r["eye_p"] >= 0.9 and "check_ms" in r for r in outcome.records)
    assert "1. Tick row 1 -> ok: the local eye sees ticked" in outcome.text
    # Per step: asked, a picture before it (after the yes), run, a picture after it, the tree read (a dialog that
    # came would end the plan).
    order = [kind for kind, _ in canvas.log]
    assert order[:2] == ["read", "list"] and order[2:7] == ["act", "picture", "picture", "read", "act"]


async def test_a_state_the_eye_does_not_see_ends_the_plan_and_the_model_decides():
    canvas = Canvas(stuck=True)  # the clicks do nothing on screen
    outcome = await runner(canvas, Eye(), run=run_in_thread)(plan(tick(0), tick(1)))
    assert not outcome.complete and acts(canvas) == 1
    assert "1. Tick row 1 -> ran, but the check failed: the local eye sees not ticked" in outcome.text
    assert "Steps after 1 were not run." in outcome.text
    assert outcome.records[0]["result"] == "check failed"


async def test_an_eye_still_loading_falls_back_to_the_model_without_failing_the_task():
    canvas = Canvas()
    eye = Eye(ready=False)
    outcome = await runner(canvas, eye, run=run_in_thread)(plan(tick(0), tick(1)))
    assert not outcome.complete and acts(canvas) == 1 and eye.started >= 1
    assert "1. Tick row 1 -> ran; whether it took effect cannot be told" in outcome.text
    assert "Do not repeat this step" in outcome.text and "check failed" not in outcome.text
    assert outcome.records[0]["result"] == "cannot tell"
    assert "The app now:" in outcome.text  # the model goes on from the app as it is, step by step


async def test_without_a_picture_after_the_step_it_falls_back_too():
    canvas = Canvas()
    eye = Eye()
    outcome = await runner(canvas, eye, answers=[None, "Not run: the run is paused."], run=run_in_thread)(
        plan(tick(0), tick(1)))
    assert not outcome.complete and acts(canvas) == 1 and len(eye.asked) == 1  # only the look before the step
    assert "cannot be told" in outcome.text and outcome.records[0]["result"] == "cannot tell"


async def test_a_refused_step_is_not_run_and_the_eye_is_not_asked():
    canvas = Canvas(refuse={"Tick row 2": "Not run: the user chose Skip."})
    eye = Eye()
    outcome = await runner(canvas, eye, run=run_in_thread)(plan(tick(0), tick(1), tick(2)))
    assert acts(canvas) == 2 and len(eye.asked) == 2 and not outcome.complete
    assert "2. Tick row 2 -> Not run: the user chose Skip." in outcome.text


async def test_a_new_instruction_stops_the_later_steps_whatever_the_eye_says():
    canvas = Canvas()
    outcome = await runner(canvas, Eye(), watch=Watch(1, canvas), run=run_in_thread)(plan(tick(0), tick(1)))
    assert acts(canvas) == 1 and not outcome.complete
    assert "The user changed the instruction" in outcome.text


async def test_a_risky_step_is_still_passed_on_as_risky():
    canvas = Canvas()
    outcome = await runner(canvas, Eye(), run=run_in_thread)(plan(tick(0), tick(1, risky=True)))
    assert outcome.complete and canvas.risky == [False, True]


async def test_a_row_already_ticked_is_not_clicked_since_the_click_may_undo_it():
    canvas = Canvas()
    canvas.painted.append(ROWS[0])  # row 1 already shows a tick
    outcome = await runner(canvas, Eye(), run=run_in_thread)(plan(tick(0), tick(1)))
    assert not outcome.complete and canvas.painted == [ROWS[0]]  # the step did not run
    assert "1. Tick row 1 -> not run: the local eye sees ticked" in outcome.text and "already" in outcome.text
    assert outcome.records[0]["result"] == "already"


async def test_a_state_not_seen_before_the_click_is_never_passed_by_a_match_after_it():
    """The box may have shown the wanted state before (unseen: unsure), the click undone it, and the picture after
    it come before the redraw: only "the other state before, the wanted one after" proves the step."""
    canvas = Canvas()

    class Unsure(Eye):
        def answer(self, image, question):
            self.asked.append(question)
            return 0.5 if len(self.asked) == 1 else super().answer(image, question)

    outcome = await runner(canvas, Unsure(), run=run_in_thread)(plan(tick(0), tick(1)))
    assert not outcome.complete and acts(canvas) == 1
    assert "1. Tick row 1 -> ran; whether it took effect cannot be told" in outcome.text
    assert "before the click" in outcome.text and outcome.records[0]["result"] == "cannot tell"


async def test_an_eye_that_becomes_ready_only_after_the_click_cannot_pass_it():
    canvas = Canvas()

    class Late(Eye):
        def ready(self):
            return self.started > 0  # not ready for the look before the click; ready after it

    outcome = await runner(canvas, Late(), run=run_in_thread)(plan(tick(0), tick(1)))
    assert not outcome.complete and acts(canvas) == 1 and outcome.records[0]["result"] == "cannot tell"


async def test_no_picture_before_the_click_cannot_pass_it_either():
    canvas = Canvas()
    outcome = await runner(canvas, Eye(), answers=["Not run: the run is paused."], run=run_in_thread)(
        plan(tick(0), tick(1)))
    assert not outcome.complete and acts(canvas) == 1 and outcome.records[0]["result"] == "cannot tell"


@pytest.mark.parametrize("expect, why", [
    ({"kind": LOOKS, "state": "ticked"}, "box"),
    ({"kind": LOOKS, "state": "unread", "box": [0, 0, 100, 30]}, "state"),
    ({"kind": LOOKS, "state": "ticked", "box": [0, 0, 10, 30]}, "box"),
    ({"kind": LOOKS, "state": "ticked", "box": [0, 0, 1300, 30]}, "box"),
    ({"kind": LOOKS, "state": "ticked", "box": [50, 0, 10, 30]}, "box"),
    ({"kind": LOOKS, "state": "ticked", "box": [0, 0, "a", 30]}, "box"),
    ({"kind": LOOKS, "state": "ticked", "box": [float("nan"), 0, float("nan"), 30]}, "finite"),
    ({"kind": LOOKS, "state": "ticked", "box": [50, 0, 200, 30]}, "hold the step's `at`"),
])
def test_a_looks_check_must_ask_a_tested_question_about_a_box_of_sensible_size(expect, why):
    step = {"kind": "click", "title": "Tick", "at": [10, 10], "expect": expect}
    with pytest.raises(InvalidStep, match=why):
        read_step(step, None, eye=True)


def test_a_looks_check_goes_only_with_a_click_at_a_point():
    """The tree gives no element positions, so a box could not be held to an element's place."""
    step = {"kind": "click", "title": "Tick", "element": 9, "label": "7",
            "expect": {"kind": LOOKS, "state": "ticked", "box": [0, 0, 100, 30]}}
    with pytest.raises(InvalidStep, match="`at`"):
        read_step(step, None, eye=True)


def test_a_looks_check_goes_only_with_a_click():
    step = {"kind": "type", "title": "Type", "text": "x", "expect": {"kind": LOOKS, "state": "ticked",
                                                                     "box": [0, 0, 100, 30]}}
    with pytest.raises(InvalidStep, match="click"):
        read_step(step, None, eye=True)
    step = {"kind": "click", "title": "Tick", "at": [10, 10],
            "expect": {"kind": LOOKS, "state": "pressed", "box": [0, 0, 100, 30]}}
    parsed = read_step(step, None, eye=True)
    assert parsed.expect.state == "pressed" and parsed.expect.box == (0.0, 0.0, 100.0, 30.0)


async def test_a_window_that_changed_size_between_the_looks_cannot_pass_the_step():
    """The same box in a picture of another size may hold another row: a match there proves nothing."""
    canvas = Canvas()

    class Resized(Pictures):
        async def latest(self, app):
            frame = await super().latest(app)
            if sum(1 for kind, _ in self.canvas.log if kind == "picture") == 1:
                return frame  # the look before the click: 200x120
            image = Image.new("RGB", (260, 160), (255, 255, 255))
            x, y = ROWS[1]
            image.paste((0, 0, 0), (x - 6, y - 6, x + 6, y + 6))  # a tick under row 2's box, in a reflowed window
            out = BytesIO()
            image.save(out, "PNG")
            return Frame(out.getvalue(), 260, 160, time.monotonic(), on_screen=True)

    run = PlanRun(canvas, sleep=instant, timeouts=FAST, frames=Resized(canvas), eye=Eye(), run=run_in_thread)
    outcome = await run(plan(tick(1), tick(2)))
    assert not outcome.complete and acts(canvas) == 1
    assert outcome.records[0]["result"] == "cannot tell" and "size" in outcome.text


def test_a_looks_box_holds_its_click_point_as_its_picture_crop_does():
    """The crop is half-open, [x0, x1) by [y0, y1): a point on the right or bottom edge is outside it."""
    for at in ([16, 8], [8, 16]):
        step = {"kind": "click", "title": "Tick", "at": at,
                "expect": {"kind": LOOKS, "state": "ticked", "box": [0, 0, 16, 16]}}
        with pytest.raises(InvalidStep, match="hold the step's `at`"):
            read_step(step, None, eye=True)
    # The crop rounds the box (16.4 -> 16, so columns 0 to 15) and the click lands on the rounded point (16.2 ->
    # column 16): the check rounds both the same way.
    for at, box in (([16.2, 8], [0, 0, 16.4, 16]), ([15.6, 8], [0, 0, 16.4, 16]), ([0.2, 8], [0.6, 0, 20, 16])):
        step = {"kind": "click", "title": "Tick", "at": at, "expect": {"kind": LOOKS, "state": "ticked", "box": box}}
        with pytest.raises(InvalidStep, match="hold the step's `at`"):
            read_step(step, None, eye=True)
    inside = {"kind": "click", "title": "Tick", "at": [0, 15.4],
              "expect": {"kind": LOOKS, "state": "ticked", "box": [0, 0, 16, 16]}}
    assert read_step(inside, None, eye=True).expect.box == (0, 0, 16, 16)


def test_the_box_asked_for_is_the_whole_row_card_or_button_not_its_checkbox():
    """GPU run 2: boxes around only the checkbox and sender left the eye unsure."""
    box = tool_schema(eye=True)["properties"]["steps"]["items"]["properties"]["expect"]["properties"]["box"]
    looks = " ".join(LOOKS_SECTION.split())
    for text in (looks, box["description"]):
        assert "whole row" in text and "not just the checkbox" in text
    assert "from its left edge to its right edge" in looks  # the size: the row's width and height


def test_the_two_sections_give_one_rule_for_a_scroll():
    """A scroll may end a plan, never come before more steps: after it the rows have moved."""
    from openskydive_bridge.plan_steps import PROMPT_SECTION, SCROLL_RULE

    assert SCROLL_RULE in PROMPT_SECTION
    assert "a list scrolls)" not in PROMPT_SECTION  # no longer a reason to stop before the scroll
    looks = " ".join(LOOKS_SECTION.split())
    assert "then scrolling" not in looks and "end the plan with the scroll" in looks
