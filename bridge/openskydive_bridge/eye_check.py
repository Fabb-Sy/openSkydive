"""``run_plan``'s ``looks`` check: after a step, the local eye says whether a part of the window shows a state.

The eye is a second local model (GUI-Owl-1.5-2B, ``eye_model``), beside the hand that finds targets
(GUI-Actor-2B, ``locate_model``). It answers yes or no to a question about a picture, and is used here only for
the three questions it was measured to answer right (GB10, 12-19; model-pick notes, sections 7 and 10), asked
in Chinese, as measured (asked in English it answers "no" to "pressed" whatever it sees):

* ``ticked``: is the checkbox in this row ticked (100% of 1200 rows);
* ``pending``: is this item still pending, not yet dealt with (100% of 51 cards; measured with the words
  "这一条报销", an expense item, which are left out here so the question fits any list);
* ``pressed``: is this button selected now (100% of 60 buttons).

Unread, whether anything is left on the whole screen, whether a save, submit or download worked, what a drag
or a drawing did, and whether a toolbar icon is selected were measured too and are not asked: the model reads
those itself.

A check takes a fresh picture of the window after the step (``pixel_check.picture``: asked about like every
read), cuts the step's ``box`` out of it and asks the eye, off the event loop. Three answers (``Seen``):

* ``MATCH``: the eye says the wanted state (a probability of "yes" of at least ``YES_AT``, or at most ``NO_AT``
  for a "not" state);
* ``MISMATCH``: the eye says the opposite, again on every picture until ``TIMEOUT`` (a page may still be
  drawing the change);
* ``UNKNOWN``: the eye cannot tell, which is never a pass: it is loading, failed, too slow, unsure (between
  the two thresholds), or there is no usable picture taken after the step (refused, window not on screen,
  stale coordinates, the box not on the picture).

An eye that is not loaded yet is started loading in the background and the check is ``UNKNOWN`` at once: the
plan goes back to the model rather than wait half a minute.

Nothing here clicks. A picture is judged only if it was taken after the step ran (``after``), so a picture
from before it never confirms it; the eye's pictures are never clicked on, so the hand's 0.6 s limit
(``watch_area.MAX_AGE``) does not come into it.
"""

import asyncio
import math
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Awaitable, Callable, Protocol

if TYPE_CHECKING:  # plan_steps reads this module's states, and window_frames imports plan_steps
    from .window_frames import FrameSource

KIND = "looks"
_SUFFIX = "只回答“是”或“否”。"
QUESTIONS = {
    "ticked": "这一行的复选框打勾了吗？ " + _SUFFIX,
    "pending": "这一条还是待处理的吗（还没有被处理过）？ " + _SUFFIX,
    "pressed": "这个按钮现在是选中状态吗？ " + _SUFFIX,
}
STATES = {**{name: (name, True) for name in QUESTIONS}, **{f"not_{name}": (name, False) for name in QUESTIONS}}
_SAID = {"ticked": ("ticked", "not ticked"), "pending": ("pending", "not pending"),
         "pressed": ("pressed", "not pressed")}

YES_AT = 0.85  # the probability of "yes" from which the eye's answer is a yes
NO_AT = 0.15  # and up to which it is a no; between them it is not sure
TIMEOUT = 1.5  # how long a wrong answer is looked at again, as region_change waits for a change
ANSWER_TIMEOUT = 3.0  # one answer of a loaded eye takes 44-70 ms on the GB10; more is a stuck model
POLL = 0.1
MIN_SIDE = 16  # px: a box smaller than a checkbox shows the eye nothing it was measured on
MAX_BOX = (1200, 800)  # px: a row, a card or a button, not the whole window (a pending card was up to ~500 px)

MATCH, MISMATCH, UNKNOWN = "match", "mismatch", "cannot tell"


class EyeNotReady(Exception):
    """The eye is not loaded (yet, or any more)."""


class EyeError(Exception):
    """The eye ran but gave nothing usable."""


class Eye(Protocol):
    failed: str | None  # why it cannot load, once a load failed for good

    def ready(self) -> bool: ...

    def start(self) -> None:
        """Begin loading in the background, if not loaded or loading; returns at once."""

    def answer(self, image, question: str) -> float:
        """The probability of "yes" for an RGB Pillow image. Blocking; called off the event loop."""


@dataclass(frozen=True)
class Seen:
    state: str  # MATCH, MISMATCH or UNKNOWN
    detail: str
    p_yes: float | None = None
    size: tuple[int, int] | None = None  # the picture's width and height, when the eye answered on one


def wanted(state: str) -> tuple[str, bool]:
    """A ``looks`` state as (the question, the answer wanted)."""
    return STATES[state]


def said(question: str, yes: bool) -> str:
    return _SAID[question][0 if yes else 1]


def box_problem(box: object) -> str | None:
    """Why ``box`` cannot be a ``looks`` box, or None: [x0, y0, x1, y1] in the picture's pixels."""
    if not (isinstance(box, (list, tuple)) and len(box) == 4
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box)):
        return "box must be [x0, y0, x1, y1], four numbers in the app's latest screenshot's pixels"
    if not all(math.isfinite(v) for v in box):
        return "box must be four finite numbers"
    x0, y0, x1, y1 = box
    if x1 - x0 < MIN_SIDE or y1 - y0 < MIN_SIDE:
        return f"box must be at least {MIN_SIDE} px each way, with x0 < x1 and y0 < y1"
    if x1 - x0 > MAX_BOX[0] or y1 - y0 > MAX_BOX[1]:
        return (f"box must be at most {MAX_BOX[0]}x{MAX_BOX[1]} px: the row, card or button whose state is "
                "checked, not the whole window")
    return None


Run = Callable[..., Awaitable]


async def eye_verdict(
    eye: Eye | None,
    frames: "FrameSource | None",
    app,
    box: tuple[float, float, float, float],
    state: str,
    *,
    after: float,
    timeout: float = TIMEOUT,
    answer_timeout: float = ANSWER_TIMEOUT,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    run: Run = asyncio.to_thread,
) -> Seen:
    """Whether the box shows ``state`` in a picture taken after ``after``, looked at again until ``timeout``."""
    question, yes_wanted = wanted(state)
    if eye is None:
        return Seen(UNKNOWN, "no local eye runs here")
    if not eye.ready():
        if eye.failed:  # why is in the bridge's log only: it can name local files, such as the weights folder
            return Seen(UNKNOWN, "the local eye cannot run here")
        eye.start()
        return Seen(UNKNOWN, "the local eye is still loading")
    deadline = clock() + timeout
    while True:
        seen, final = await _look(eye, frames, app, box, question, yes_wanted, after, answer_timeout, run)
        if seen.state == MATCH or final or clock() >= deadline:
            return seen
        await sleep(POLL)


async def _look(eye: Eye, frames, app, box, question: str, yes_wanted: bool, after: float,
                answer_timeout: float, run: Run) -> tuple[Seen, bool]:
    """One picture, one answer, and whether looking again cannot change it."""
    from .pixel_check import NoPicture, picture
    from .window_frames import unusable

    try:
        frame, image = await picture(frames, app)
    except NoPicture as error:
        return Seen(UNKNOWN, f"no picture to look at: {error}"), True
    why = unusable(frame)
    if why is not None:
        return Seen(UNKNOWN, f"no usable picture to look at: {why}"), True
    if frame.taken_at < after:
        return Seen(UNKNOWN, "the only picture to look at was taken before the step"), False
    x0, y0, x1, y1 = box
    width, height = frame.content
    if x0 < 0 or y0 < 0 or x1 > width or y1 > height:
        return Seen(UNKNOWN, f"the box {_box(box)} is outside the window's picture ({width}x{height} px)"), True
    crop = image.crop((round(x0), round(y0), round(x1), round(y1)))
    size = (frame.width, frame.height)
    try:
        p_yes = float(await asyncio.wait_for(run(eye.answer, crop, QUESTIONS[question]), answer_timeout))
    except TimeoutError:
        timed_out = getattr(eye, "timed_out", None)
        if timed_out is not None:
            timed_out()  # its thread still runs: an eye that keeps hanging is marked failed
        return Seen(UNKNOWN, "the local eye did not answer in time"), True
    except EyeNotReady:
        return Seen(UNKNOWN, "the local eye was let go while looking"), True
    except Exception as error:  # noqa: BLE001 - whatever failed, the eye cannot tell
        return Seen(UNKNOWN, f"the local eye failed: {type(error).__name__}"), True
    if not 0.0 <= p_yes <= 1.0:
        return Seen(UNKNOWN, "the local eye gave no probability"), True
    if p_yes >= YES_AT or p_yes <= NO_AT:
        yes = p_yes >= YES_AT
        state = MATCH if yes == yes_wanted else MISMATCH
        return Seen(state, f"the local eye sees {said(question, yes)} in {_box(box)}", p_yes, size), False
    return Seen(UNKNOWN, f"the local eye is not sure whether {_box(box)} is {said(question, True)} "
                         f"(p={p_yes:.2f})", p_yes, size), False


def _box(box) -> str:
    return "[" + ", ".join(f"{v:g}" for v in box) + "]"
