"""Plan mode: one planner call returns the next stretch of steps, each with a check the fast path
can run without the model.

Beside :class:`~openskydive.planner.planner.Planner` (one action per call), :class:`PlanPlanner`
answers through one strict tool (``plan``): an ordered list of steps, each an ``Action`` (the same
fields and validation as ``act``) plus an ``expect`` clause:

- ``region_change``: pixels near the step's place change (frames only);
- ``screen_change``: something in the window changes, e.g. a sheet or a new section appears
  (frames only); also the right check for a step that opens a dialog;
- ``tree_text``: after the step, the accessibility tree contains ``text`` (one tree read through
  the serial driver, so use it only where pixels cannot tell, e.g. a computed value);
- ``none``: nothing to check (e.g. a key that changes nothing visible).

A step may instead be a *stream step* (``stream``: ``when`` or ``while``): the planner gives only
words (what to watch for, what else to react to, when to stop, a time limit) and the fast model
watches the live screen and clicks from pixels, with no planner call and no accessibility tree in
between (:mod:`openskydive.loop.stream_step`).

The plan reaches only as far as the planner can predict from the current observation; the runner
comes back with what happened (plan finished, a check that failed, a target it could not find,
a risky step, an unexplained screen change) and asks for the next stretch.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from openskydive.actions import Action

from .model import Model, Reply
from .observe import Observation
from .planner import (ACT_TOOL, SYSTEM_PROMPT, InvalidAction, Step, _add, _nullable, is_secret_field, render_user,
                      validate)

EXPECT_KINDS = ["region_change", "screen_change", "tree_text", "none"]
MAX_PLAN_STEPS = 12
STREAM_MODES = ["none", "when", "while"]
MAX_STREAM_SECONDS = 120.0
MAX_ALSO = 2


@dataclass(frozen=True)
class Expect:
    kind: str = "none"  # one of EXPECT_KINDS
    text: str | None = None  # tree_text: what the tree must contain

    def describe(self) -> str:
        return f"tree shows {self.text!r}" if self.kind == "tree_text" else self.kind


@dataclass(frozen=True)
class StreamSpec:
    """A step the fast model carries out on the live screen. Words only; no positions.

    ``when``: wait until ``target`` is on screen, click it once, done; ``seconds`` is how long to
    wait before giving up. ``while``: click ``target`` every time it is on screen, until ``until``
    (a description of something that shows the work is finished) is on screen, ``count`` clicks
    on the target took effect, or ``seconds`` have passed. ``also``: other things to click
    whenever they show up meanwhile (a dialog's button)."""

    mode: str  # "when" | "while"
    target: str
    seconds: float
    also: tuple[str, ...] = ()
    until: str | None = None
    count: int = 0

    def describe(self) -> str:
        if self.mode == "when":
            return f"when {self.target!r} appears, click it (wait up to {self.seconds:g} s)"
        end = [f"{self.until!r} appears"] if self.until else []
        end += [f"{self.count} clicks"] if self.count else []
        end.append(f"{self.seconds:g} s")
        also = f", also {', '.join(map(repr, self.also))}" if self.also else ""
        return f"while: click {self.target!r} each time it appears{also}, until {' or '.join(end)}"


@dataclass
class PlanStep:
    action: Action
    expect: Expect = field(default_factory=Expect)
    stream: StreamSpec | None = None  # set: ``action`` is the click on ``stream.target``, run by the stream


@dataclass
class PlanDecision:
    steps: list[PlanStep]
    latency_ms: float = 0.0
    usage: dict[str, int] = field(default_factory=dict)
    calls: int = 1
    errors: list[str] = field(default_factory=list)


def _step_schema() -> dict:
    s = copy.deepcopy(ACT_TOOL["input_schema"])
    s["properties"]["expect"] = {
        "type": "object", "additionalProperties": False, "required": ["kind", "text"],
        "description": "What will be visibly true right after this step, checked without you.",
        "properties": {
            "kind": {"type": "string", "enum": EXPECT_KINDS},
            "text": {"type": ["string", "null"], "description": "tree_text only: exact text the tree will "
                                                                "contain after the step (e.g. the display value)."},
        },
    }
    s["properties"]["seconds"] = _nullable("number", "wait: seconds, at most 10. Stream step: its time limit, "
                                                     f"at most {MAX_STREAM_SECONDS:g}.")
    s["properties"]["stream"] = {
        "type": "string", "enum": STREAM_MODES,
        "description": "`none` for an ordinary step. `when` or `while` make this a stream step (kind must be "
                       "`click` with `target`; `seconds` is its time limit): see the system prompt."}
    s["properties"]["also"] = {
        "type": "array", "items": {"type": "string"},
        "description": f"Stream steps only, else empty: up to {MAX_ALSO} other visual descriptions to click whenever "
                       "they appear meanwhile (e.g. 'the OK button of a dialog')."}
    s["properties"]["until"] = _nullable("string", "`while` only: visual description of something that is on screen "
                                                   "only once the work is finished (e.g. 'the word Done').")
    s["properties"]["count"] = _nullable("number", "`while` only: stop after this many clicks on the target took effect.")
    s["required"] = s["required"] + ["expect", "stream", "also", "until", "count"]
    return s


PLAN_TOOL = {
    "name": "plan",
    "description": "Give the next steps to perform on the user's screen, in order, each with its check. "
                   "Call this once per turn.",
    "strict": True,
    "input_schema": {
        "type": "object", "additionalProperties": False, "required": ["steps"],
        "properties": {"steps": {"type": "array", "items": _step_schema(),
                                 "description": f"1 to {MAX_PLAN_STEPS} steps."}},
    },
}

PLAN_PROMPT = SYSTEM_PROMPT.replace(
    "Decide the single next step and call the `act` tool exactly once. Do not answer in prose.",
    "Plan the next steps and call the `plan` tool exactly once. Do not answer in prose.",
) + """
Planning (you call `plan`, not `act`; each step has the fields of a single step plus `expect`):
- Give the steps in order as far as you can predict them from THIS screen. A fast executor carries \
them out one after another without asking you, and comes back to you with what happened when the \
plan is finished or something did not go as expected. Stop the plan where the screen will change \
in a way you cannot predict (a page loads, a menu or dialog opens whose contents you have not seen); \
you will see the new screen next turn.
- Element numbers stay valid for the whole plan only for elements already in this tree. Use \
`target` (visual description) for things you can see on the screenshot but not in the tree.
- `expect` is what the executor checks right after the step, from the screen alone: \
`region_change` (pixels near the step's place change: a button highlights, a field shows typed \
text, a drawing changes colour), `screen_change` (the window changes somewhere: a dialog, sheet or \
new content appears), `tree_text` with `text` (the accessibility tree will contain exactly this \
text, e.g. a calculator display value; costs a tree read, use it for values pixels cannot verify) \
or `none` (nothing visible to check). Choose the most specific check that will surely hold if the \
step worked.
- A risky step (submit, send, delete, pay) may be in the plan; the executor stops before it and you \
will be asked to confirm it on a fresh screen. Put it last.
- `done` runs only if every check before it held: a failed check brings you back first. So when \
the last step's check proves the goal (a `tree_text` showing the result value or the submitted \
state), end the plan with `done`; that saves a whole turn. Without such a check, end without \
`done` and you will see the result.
- `ask` and `done` end a plan; nothing after them runs.

Stream steps (for things that appear at times you cannot predict, or that must be handled faster \
than you can be asked):
- A step with `stream` = `when` or `while` is carried out by a fast vision model that watches the \
live screen and clicks the moment what you describe is there. It needs no accessibility tree and \
is not slowed by you: use it for things that will appear later, appear repeatedly, or move.
- `when`: "when <target> appears, click it once". Set `kind` `click`, `target` (a short visual \
description of what will appear), `seconds` (how long to wait at most, up to 120). Use it for one \
thing that is not on screen yet, e.g. a button that shows up after loading.
- `while`: "click <target> every time it appears". Set `kind` `click`, `target`, `seconds` (the \
longest the whole activity may take, up to 120) and how it ends: `until` (a visual description \
of something that is on screen only when the work is finished, e.g. 'the word Done') and/or \
`count` (stop after that many clicks took effect). `also` lists other things to click whenever \
they show up meanwhile, e.g. 'the OK button of a dialog'. Use it for repeated reactions: targets \
that keep appearing, pop-ups that must be dismissed as they come.
- The fast model only finds what your words describe by sight. Describe each thing by what it \
looks like (colour, shape, label), unambiguously against everything else on the screen, in a few \
words. It cannot read numbers reliably, count, or judge states; keep such conditions for yourself.
- Stream steps use `expect` `none`, `element` null and are never `risky`: do not use them for \
anything that sends, submits, deletes or pays.
- After a stream step ends you are told what it did (clicks, why it ended). If it ended by its \
time limit or you gave no `until`, look at the screen before `done`. If `until` proves the goal, \
you may put `done` right after it.
- An ordinary step has `stream` `none`, `also` empty, `until` and `count` null.
"""


def validate_plan(data, obs: Observation) -> list[PlanStep]:
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        raise InvalidAction("plan needs a list `steps`")
    raw = data["steps"]
    if not 1 <= len(raw) <= MAX_PLAN_STEPS:
        raise InvalidAction(f"plan needs 1 to {MAX_PLAN_STEPS} steps, got {len(raw)}")
    steps = []
    for i, s in enumerate(raw, 1):
        if not isinstance(s, dict):
            raise InvalidAction(f"step {i} must be an object")
        s = dict(s)
        ex = s.pop("expect", None) or {"kind": "none", "text": None}
        mode, also, until, count = s.pop("stream", None) or "none", s.pop("also", None) or [], s.pop("until", None), s.pop("count", None)
        try:
            action = validate(s, obs)
            stream = validate_stream(action, mode, also, until, count)
        except InvalidAction as e:
            raise InvalidAction(f"step {i}: {e}") from None
        if stream is not None:
            steps.append(PlanStep(action, Expect(), stream))
            continue
        if not isinstance(ex, dict) or ex.get("kind") not in EXPECT_KINDS:
            raise InvalidAction(f"step {i}: expect.kind must be one of {EXPECT_KINDS}")
        text = ex.get("text")
        if ex["kind"] == "tree_text" and not (isinstance(text, str) and text.strip()):
            raise InvalidAction(f"step {i}: tree_text needs text")
        if action.kind == "type" and is_secret_field(obs, action.element):
            action = Action(kind="ask", reason="secret entry",
                            text="This step needs a password or other secret. Please type it yourself, "
                                 "then tell me to continue.")
        steps.append(PlanStep(action, Expect(ex["kind"], text.strip() if ex["kind"] == "tree_text" else None)))
        if action.kind in ("done", "ask"):
            break
    return steps


def validate_stream(action: Action, mode, also, until, count) -> StreamSpec | None:
    """The stream fields of a step; None for an ordinary step."""
    if mode not in STREAM_MODES:
        raise InvalidAction(f"stream must be one of {STREAM_MODES}")
    if not isinstance(also, list) or not all(isinstance(x, str) for x in also):
        raise InvalidAction("also must be a list of strings")
    also = tuple(x.strip() for x in also if x.strip())
    if until is not None and not isinstance(until, str):
        raise InvalidAction("until must be a string or null")
    until = (until or "").strip() or None
    if count is not None and (isinstance(count, bool) or not isinstance(count, (int, float)) or count < 0 or count != int(count)):
        raise InvalidAction("count must be a whole number or null")
    count = int(count or 0)
    if mode == "none":
        if also or until or count:
            raise InvalidAction("also, until and count belong to stream steps only")
        return None
    if action.kind != "click" or not action.target or action.element:
        raise InvalidAction("a stream step is kind `click` with a visual `target` and no element")
    if action.risky:
        raise InvalidAction("a stream step cannot be risky; give the risky click as an ordinary step")
    if not 0 < action.seconds <= MAX_STREAM_SECONDS:
        raise InvalidAction(f"a stream step needs seconds in (0, {MAX_STREAM_SECONDS:g}]")
    if len(also) > MAX_ALSO:
        raise InvalidAction(f"also takes at most {MAX_ALSO} descriptions")
    if mode == "when" and (until or count):
        raise InvalidAction("`when` clicks once; until and count belong to `while`")
    return StreamSpec(mode, action.target, action.seconds, also, until, count)


class PlanPlanner:
    """``planner(task, obs, history, note) -> PlanDecision``. ``note`` says why the runner came back."""

    system = [{"type": "text", "text": PLAN_PROMPT, "cache_control": {"type": "ephemeral"}}]
    tools = [PLAN_TOOL]

    def __init__(self, model: Model, max_history: int = 25):
        self.model = model
        self.max_history = max_history

    def __call__(self, task: str, obs: Observation, history: list[Step], note: str = "") -> PlanDecision:
        content = render_user(task, obs, history, self.max_history)
        if note:
            content[-1] = {"type": "text", "text": content[-1]["text"] + f"\n\nWhy you are asked now: {note}"}
        messages = [{"role": "user", "content": content}]
        d = PlanDecision(steps=[], calls=0)
        for _ in range(2):
            reply: Reply = self.model(self.system, self.tools, messages)
            d.calls += 1
            d.latency_ms += reply.latency_ms
            _add(d.usage, reply.usage)
            if reply.stop_reason == "refusal":
                d.steps = [PlanStep(Action(kind="ask", text="The model declined this step. What would you like to do?",
                                           reason="model refusal"))]
                d.errors.append("refusal")
                return d
            calls = [c for c in reply.tool_calls if c[1] == "plan"]
            try:
                if len(calls) != 1:
                    raise InvalidAction(f"call the plan tool exactly once (got {len(calls)} calls)")
                d.steps = validate_plan(calls[0][2], obs)
                return d
            except InvalidAction as e:
                d.errors.append(str(e))
                messages.append({"role": "assistant", "content": reply.content})
                if reply.tool_calls:
                    messages.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": cid, "is_error": True,
                         "content": f"Invalid: {e}. Call plan again with corrected steps."}
                        for cid, _, _ in reply.tool_calls]})
                else:
                    messages.append({"role": "user", "content": f"Invalid: {e}. Call the plan tool now."})
        d.steps = [PlanStep(Action(kind="ask", reason="invalid planner output",
                                   text=f"I could not make a valid plan ({d.errors[-1]}). What should I do?"))]
        return d

