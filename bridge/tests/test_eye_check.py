"""The eye's check: after a step, a fresh picture's box, one of three tested questions, and an answer of three kinds."""

import asyncio
from io import BytesIO

import pytest
from PIL import Image

from openskydive_bridge.eye_check import (
    MATCH,
    MISMATCH,
    NO_AT,
    QUESTIONS,
    STATES,
    UNKNOWN,
    YES_AT,
    EyeError,
    EyeNotReady,
    eye_verdict,
    wanted,
)
from openskydive_bridge.window_frames import Frame


def png(width=200, height=120, colour=(255, 255, 255)) -> bytes:
    out = BytesIO()
    Image.new("RGB", (width, height), colour).save(out, "PNG")
    return out.getvalue()


class Clock:
    def __init__(self):
        self.now = 10.0

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds
        await asyncio.sleep(0)


class Frames:
    """Fresh pictures, each taken at the clock's time, or the answers given instead (text, a Frame, an error)."""

    def __init__(self, clock, answers=None, width=200, height=120):
        self.clock, self.answers, self.width, self.height = clock, list(answers or []), width, height
        self.reads = 0

    async def latest(self, app):
        self.reads += 1
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            if answer is not None:
                return answer
        return Frame(png(self.width, self.height), self.width, self.height, self.clock(), on_screen=True)


class Eye:
    """A stand-in eye: answers the probability of "yes" from a list, in turn (the last one repeats)."""

    def __init__(self, answers=(0.99,), ready=True, failed=None):
        self.answers = list(answers)
        self._ready = ready
        self.failed = failed
        self.asked: list[tuple[tuple[int, int], str]] = []
        self.started = 0

    def ready(self):
        return self._ready

    def start(self):
        self.started += 1

    def answer(self, image, question):
        self.asked.append((image.size, question))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


async def same_thread(function, *args):
    return function(*args)


def verdict(eye, frames, clock, state="ticked", box=(10, 20, 110, 60), after=None, **kwargs):
    return eye_verdict(eye, frames, "Chrome", box, state, after=clock() if after is None else after,
                       clock=clock, sleep=clock.sleep, run=same_thread, **kwargs)


def test_only_the_three_tested_questions_are_asked_and_only_in_chinese():
    assert set(QUESTIONS) == {"ticked", "pending", "pressed"}
    assert set(STATES) == {"ticked", "not_ticked", "pending", "not_pending", "pressed", "not_pressed"}
    for question in QUESTIONS.values():
        assert question.endswith("只回答“是”或“否”。")
        assert not any("a" <= ch.lower() <= "z" for ch in question)
    assert wanted("ticked") == ("ticked", True) and wanted("not_pressed") == ("pressed", False)
    assert 0.5 < YES_AT < 1 and 0 < NO_AT < 0.5


async def test_the_state_seen_holds_and_the_eye_saw_only_the_box():
    clock = Clock()
    eye = Eye([0.97])
    found = await verdict(eye, Frames(clock), clock)
    assert found.state == MATCH and "ticked" in found.detail
    assert eye.asked == [((100, 40), QUESTIONS["ticked"])]
    assert found.p_yes == pytest.approx(0.97)


async def test_the_opposite_state_is_wanted_with_a_no():
    clock = Clock()
    found = await verdict(Eye([0.02]), Frames(clock), clock, state="not_pending")
    assert found.state == MATCH


async def test_a_wrong_answer_is_looked_at_again_until_the_time_runs_out_then_fails():
    clock = Clock()
    frames = Frames(clock)
    found = await verdict(Eye([0.03]), frames, clock, timeout=0.5)
    assert found.state == MISMATCH and "not ticked" in found.detail
    assert frames.reads > 1  # the page may still be drawing: it looked again


async def test_a_wrong_answer_that_turns_right_holds():
    clock = Clock()
    found = await verdict(Eye([0.03, 0.03, 0.96]), Frames(clock), clock, timeout=1.5)
    assert found.state == MATCH


async def test_an_unsure_answer_is_never_a_pass():
    clock = Clock()
    found = await verdict(Eye([0.5]), Frames(clock), clock, timeout=0.3)
    assert found.state == UNKNOWN and "not sure" in found.detail


async def test_an_eye_still_loading_cannot_tell_and_starts_loading_without_waiting():
    clock = Clock()
    eye = Eye(ready=False)
    found = await verdict(eye, Frames(clock), clock)
    assert found.state == UNKNOWN and "loading" in found.detail
    assert eye.started == 1 and eye.asked == []


async def test_an_eye_that_failed_to_load_cannot_tell_and_leaves_why_to_the_log():
    """Why it failed can name local files (the weights folder): the model hears only that it cannot run."""
    clock = Clock()
    failed = "model.safetensors in /Users/someone/.cache/huggingface/hub is not the pinned revision"
    found = await verdict(Eye(ready=False, failed=failed), Frames(clock), clock)
    assert found.state == UNKNOWN and "cannot run" in found.detail
    assert "/Users/someone" not in found.detail and "safetensors" not in found.detail


@pytest.mark.parametrize("error", [EyeError("scores were not finite"), EyeNotReady("unloaded"), RuntimeError("x")])
async def test_an_eye_that_raises_cannot_tell(error):
    clock = Clock()
    found = await verdict(Eye([error]), Frames(clock), clock)
    assert found.state == UNKNOWN


async def test_an_eye_that_does_not_answer_in_time_cannot_tell():
    clock = Clock()

    async def never(function, *args):
        await asyncio.Event().wait()

    eye = Eye()
    eye.timeouts = 0
    eye.timed_out = lambda: setattr(eye, "timeouts", eye.timeouts + 1)
    found = await eye_verdict(eye, Frames(clock), "Chrome", (10, 20, 110, 60), "ticked", after=clock(),
                              clock=clock, sleep=clock.sleep, run=never, answer_timeout=0.01)
    assert found.state == UNKNOWN and "in time" in found.detail
    assert eye.timeouts == 1  # the eye is told, so one that keeps hanging is marked failed


async def test_without_a_picture_it_cannot_tell():
    clock = Clock()
    found = await verdict(Eye(), Frames(clock, ["Not run: Paint is not shared in Private mode."]), clock)
    assert found.state == UNKNOWN and "Private mode" in found.detail


async def test_a_window_off_screen_or_with_stale_coordinates_cannot_tell():
    clock = Clock()
    off = Frame(png(), 200, 120, clock(), on_screen=False)
    found = await verdict(Eye(), Frames(clock, [off]), clock)
    assert found.state == UNKNOWN and "not on screen" in found.detail
    stale = Frame(png(), 200, 120, clock(), on_screen=True, points_usable=False)
    found = await verdict(Eye(), Frames(clock, [stale]), clock)
    assert found.state == UNKNOWN


async def test_a_picture_from_before_the_step_is_never_judged():
    clock = Clock()
    old = Frame(png(), 200, 120, clock() - 1.0, on_screen=True)
    eye = Eye()
    found = await verdict(eye, Frames(clock, [old, old, old, old, old, old, old, old, old, old, old, old, old, old,
                                              old, old, old, old, old, old]), clock, timeout=0.3)
    assert found.state == UNKNOWN and "before the step" in found.detail and eye.asked == []


async def test_a_box_outside_the_picture_cannot_tell():
    clock = Clock()
    eye = Eye()
    found = await verdict(eye, Frames(clock), clock, box=(150, 80, 260, 110))
    assert found.state == UNKNOWN and "outside" in found.detail and eye.asked == []
