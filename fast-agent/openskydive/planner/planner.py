"""Decide the next :class:`~openskydive.actions.Action` from the task, the screen and the history.

One model call per step, answered through one strict tool (``act``) whose fields are the
planner-settable fields of ``Action``. The reply is validated here as well (unknown fields,
wrong types, an element identifier not in the observation, missing text); an invalid reply is
sent back as a tool error and retried once, then the step becomes ``ask``.

Cache-friendly by construction: the tool list and system prompt are fixed text (no time, no
ids) with a cache breakpoint on the system prompt; everything that changes per step is in the
single user message after it.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from typing import Any

from openskydive.actions import POINTER_KINDS, Action

from .model import Model, Reply
from .observe import Observation

KINDS = ["click", "double_click", "type", "key", "scroll", "drag", "wait", "done", "ask"]
FIELDS = ("kind", "label", "element", "target", "to_target", "text", "dx", "dy", "seconds", "risky", "reason")


def _nullable(t: str, desc: str) -> dict:
    return {"type": [t, "null"], "description": desc}


ACT_TOOL = {
    "name": "act",
    "description": "Perform exactly one next step on the user's screen. Call this once per turn.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": list(FIELDS),
        "properties": {
            "kind": {"type": "string", "enum": KINDS},
            "label": _nullable("string", "With `element`: that element's label copied from the tree, the words "
                                         "right after its number (for '18 button 2' give 'button 2'). Write it "
                                         "first, then take the number written in front of it. Else null."),
            "element": _nullable("string", "Element number from the accessibility tree, exactly as shown. "
                                           "Use when the target is in the tree."),
            "target": _nullable("string", "Short unambiguous visual description of where to act, only when "
                                          "the target is NOT in the tree (e.g. 'the yellow star on the canvas')."),
            "to_target": _nullable("string", "drag only: visual description of the drop place."),
            "text": _nullable("string", "type: the text. key: a chord like 'cmd+t' or 'return'. "
                                        "ask: the question for the user. done: one-sentence summary."),
            "dx": _nullable("number", "scroll: lines right (negative: left)."),
            "dy": _nullable("number", "scroll: lines down (negative: up)."),
            "seconds": _nullable("number", "wait: seconds, at most 10."),
            "risky": {"type": "boolean", "description": "True if this step sends, submits, deletes, pays, "
                                                         "publishes or is otherwise hard to undo."},
            "reason": {"type": "string", "description": "One short sentence: why this step."},
        },
    },
}

SYSTEM_PROMPT = """\
You operate a Mac for the user, one step at a time. Each turn you get the user's task, the steps \
taken so far with their results, the accessibility tree of the app being observed and usually a \
screenshot. Decide the single next step and call the `act` tool exactly once. Do not answer in prose.

How to name the place of a pointer step (click, double_click, scroll, drag):
- If the target appears in the accessibility tree, set `element` to its number exactly as written \
in the tree (e.g. "14") and leave `target` null. This is always preferred: it is precise.
- Only if the target is not in the tree (drawn on a canvas, inside an image or a game, or the tree \
lacks it), leave `element` null and set `target` to a short, unambiguous visual description a vision \
model can find on the screenshot: what it looks like and where ("the yellow star at the left of the \
canvas below the Fruit buttons"). One target, no alternatives.
- An unnamed, empty `container` is never the target itself: if what you need is visible on the \
screenshot but no tree element names it, use `target`.
- Never invent an element number. Use only numbers present in the current tree; numbers from earlier \
turns may have changed.
- In the tree every element starts with its number, then its label: in "17 1 | 18 2 | 19 3 | 20 +" \
the button labelled "2" is element "18", not "20". Never use a label as the number. With every \
`element` give `label`, the words after that number in the tree; a step whose label and number do \
not belong together is rejected.
- For `type`, set `element` to the text field when it is in the tree. The text must be one line; \
press Return or other keys with a separate `key` step (`text` like "return", "esc", "cmd+a").

Safety:
- Set `risky` true for any step that sends, submits, posts, deletes, pays, buys, publishes, or is \
otherwise hard to undo. The user will be asked to confirm it. Be honest; when unsure, mark it risky.
- Never type a password, passcode, card number, or any other secret, and never log in on the user's \
behalf. If the task needs a secret, a payment, or a login, use `ask` and tell the user what to do \
themselves.
- If the task is ambiguous, or the screen does not show what the task assumes, use `ask` with one \
short question.

Finishing:
- When the goal is visibly met on the current screen, use `done` with a one-sentence summary in `text`.
- If the last step failed or the target was not found, try a different way; do not repeat a step \
that had no effect.
- Use `wait` (a few seconds) only when something is visibly loading.
"""

_SECRET_FIELD = re.compile(r"Protected: true|安全文本栏|secure text|password", re.IGNORECASE)


class InvalidAction(ValueError):
    pass


def short_element(element: str | None) -> str | None:
    """The tree number of an element identifier (``"<selector>#11"`` -> ``"11"``)."""
    return element.rsplit("#", 1)[-1] if element else element


def _element_line(obs: Observation, element: str) -> str:
    element = short_element(element)
    m = re.search(rf"(?m)^.*(?:^|\t|: |\| ){re.escape(element)} [^|\n]*", obs.tree)
    return m.group(0).strip() if m else ""


def element_label(obs: Observation, element: str) -> str:
    """The words the tree shows after an element's number, up to the next element on that line."""
    m = re.search(rf"(?m)(?:^|\t|: |\| ){re.escape(short_element(element))} ([^|\n]*)", obs.tree)
    return m.group(1).strip() if m else ""


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u200e", "")).strip().casefold()


def is_secret_field(obs: Observation, element: str | None) -> bool:
    return bool(element) and bool(_SECRET_FIELD.search(_element_line(obs, element)))


def validate(data: Any, obs: Observation) -> Action:
    """Tool input to an :class:`Action`, or :class:`InvalidAction` saying what is wrong."""
    if not isinstance(data, dict):
        raise InvalidAction("the tool input must be an object")
    unknown = set(data) - set(FIELDS)
    if unknown:
        raise InvalidAction(f"unknown fields: {sorted(unknown)}")
    kind = data.get("kind")
    if kind not in KINDS:
        raise InvalidAction(f"kind must be one of {KINDS}, got {kind!r}")

    def s(name: str) -> str | None:
        v = data.get(name)
        if v is None:
            return None
        if not isinstance(v, str):
            raise InvalidAction(f"{name} must be a string or null")
        return v.strip() or None

    def n(name: str) -> float:
        v = data.get(name)
        if v is None:
            return 0.0
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise InvalidAction(f"{name} must be a number or null")
        return float(v)

    element, target, to_target, text = s("element"), s("target"), s("to_target"), s("text")
    element = short_element(element)
    dx, dy, seconds = n("dx"), n("dy"), n("seconds")
    risky = data.get("risky", False)
    if not isinstance(risky, bool):
        raise InvalidAction("risky must be true or false")
    reason = data.get("reason") or ""
    if not isinstance(reason, str):
        raise InvalidAction("reason must be a string")

    if element is not None and element not in obs.elements:
        raise InvalidAction(f"element {element!r} is not in the current accessibility tree; use a number "
                            f"shown in the tree, or a visual target")
    label = s("label")
    if element is not None and label is not None:
        # The number and the label must name the same element: a label's digits taken for a
        # number ("9" for the key 9, which is element 11) would otherwise click another control.
        shown = element_label(obs, element)
        want, have = _plain(label), _plain(shown)
        same_name = " " in want and " " in have and want.split(" ", 1)[1] == have.split(" ", 1)[1]  # role word translated
        if shown and want not in have and have not in want and not same_name:
            raise InvalidAction(f"element {element} is {shown!r} in the tree, not {label!r}; find {label!r} in "
                                f"the tree and use the number written in front of it")
    if kind in POINTER_KINDS:
        if (element is None) == (target is None):
            raise InvalidAction(f"{kind} needs exactly one of element or target")
        if kind == "drag" and to_target is None:
            raise InvalidAction("drag needs to_target")
    elif kind != "type" and (element or target):
        raise InvalidAction(f"{kind} takes no element or target")
    if kind in ("type", "key", "ask", "done") and not text:
        raise InvalidAction(f"{kind} needs text")
    if kind == "type" and any(ord(c) < 32 for c in data["text"]):
        raise InvalidAction("type text must be one line without control characters; press Return with a key step")
    if kind == "scroll" and dx == 0 and dy == 0:
        raise InvalidAction("scroll needs dx or dy")
    if kind == "wait" and not 0 < seconds <= 10:
        raise InvalidAction("wait needs seconds in (0, 10]")
    if element is not None:
        element = obs.element_id(element)
    return Action(kind=kind, element=element, target=target, to_target=to_target, text=text,
                  dx=dx, dy=dy, seconds=seconds, risky=risky, reason=reason.strip())


@dataclass
class Step:
    """One step of history as the planner sees it."""

    action: Action
    result: str  # e.g. "ok", "failed: ...", "target not found: ..."


@dataclass
class Decision:
    action: Action
    latency_ms: float = 0.0
    usage: dict[str, int] = field(default_factory=dict)
    calls: int = 1
    errors: list[str] = field(default_factory=list)


def describe(a: Action) -> str:
    where = f" element {short_element(a.element)}" if a.element else (f" target {a.target!r}" if a.target else "")
    extra = ""
    if a.kind == "drag":
        extra = f" to {a.to_target!r}"
    if a.kind in ("type", "key"):
        extra = f" {a.text!r}"
    if a.kind == "scroll":
        extra = f" dx={a.dx:g} dy={a.dy:g}"
    if a.kind == "wait":
        extra = f" {a.seconds:g}s"
    if a.kind in ("ask", "done"):
        extra = f": {a.text}"
    return f"{a.kind}{where}{extra}" + (" [risky]" if a.risky else "")


def render_user(task: str, obs: Observation, history: list[Step], max_history: int = 15) -> list[dict]:
    lines = [f"Task: {task}", ""]
    if history:
        lines.append("Steps so far:")
        shown = history[-max_history:]
        first = len(history) - len(shown) + 1
        for i, st in enumerate(shown, first):
            lines.append(f"{i}. {describe(st.action)} -> {st.result}")
    else:
        lines.append("Steps so far: none.")
    lines += ["", f"Accessibility tree ({obs.app or 'frontmost app'}):", obs.tree or "(empty)"]
    if obs.image_png is None:
        lines += ["", "No screenshot this step."]
    content: list[dict] = []
    if obs.image_png is not None:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.standard_b64encode(obs.image_png).decode()}})
    content.append({"type": "text", "text": "\n".join(lines)})
    return content


def _add(total: dict[str, int], usage: dict[str, int]) -> None:
    for k, v in usage.items():
        total[k] = total.get(k, 0) + v


class Planner:
    """``planner(task, obs, history) -> Decision``. ``model`` is any :class:`Model` callable."""

    system = [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]
    tools = [ACT_TOOL]

    def __init__(self, model: Model, max_history: int = 15):
        self.model = model
        self.max_history = max_history

    def __call__(self, task: str, obs: Observation, history: list[Step]) -> Decision:
        messages = [{"role": "user", "content": render_user(task, obs, history, self.max_history)}]
        d = Decision(action=Action(kind="ask"), calls=0)
        for attempt in range(2):
            reply: Reply = self.model(self.system, self.tools, messages)
            d.calls += 1
            d.latency_ms += reply.latency_ms
            _add(d.usage, reply.usage)
            if reply.stop_reason == "refusal":
                d.action = Action(kind="ask", text="The model declined this step. What would you like to do?",
                                  reason="model refusal")
                d.errors.append("refusal")
                return d
            acts = [c for c in reply.tool_calls if c[1] == "act"]
            try:
                if len(acts) != 1:
                    raise InvalidAction(f"call the act tool exactly once (got {len(acts)} calls)")
                action = validate(acts[0][2], obs)
                if action.kind == "type" and is_secret_field(obs, action.element):
                    action = Action(kind="ask", reason="secret entry",
                                    text="This step needs a password or other secret. Please type it yourself, "
                                         "then tell me to continue.")
                d.action = action
                return d
            except InvalidAction as e:
                d.errors.append(str(e))
                messages.append({"role": "assistant", "content": reply.content})
                if reply.tool_calls:
                    messages.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": cid, "is_error": True,
                         "content": f"Invalid: {e}. Call act again with a corrected step."}
                        for cid, _, _ in reply.tool_calls]})
                else:
                    messages.append({"role": "user", "content": f"Invalid: {e}. Call the act tool now."})
        d.action = Action(kind="ask", reason="invalid planner output",
                          text=f"I could not decide a valid next step ({d.errors[-1]}). What should I do?")
        return d
