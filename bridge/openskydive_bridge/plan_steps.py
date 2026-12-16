"""The steps of ``run_plan``: what the model may write, how each is checked against the app's tree, and its code.

A plan is a few steps in one app, each with a check that runs without the model. Every step
becomes a short piece of computer-use SDK code that reaches the app only through
``computer.app(<the app>)`` and its elements: the driver's object input, which works with the
app in the background and never moves the user's pointer or takes the foreground. Nothing here
writes ``computer.click`` or other desktop-wide input. The code is what the bridge's gate is
asked about and what the driver runs, so a step is checked exactly as a ``computer_use`` call is.

The element rules come from PR #6's planner (the label beside each number, the check a toggle
needs, password fields); the label comparison is its ``labels_match`` with the states and roles
the tree writes beside a name.
"""

import json
import math
import re
from dataclasses import dataclass

TOOL = "run_plan"
KINDS = ("click", "double_click", "type", "key", "scroll", "wait")
EXPECT_KINDS = ("tree_text", "screen_change", "none")
DIRECTIONS = ("up", "down", "left", "right")
MAX_STEPS = 12
MAX_WAIT = 10.0
MAX_PAGES = 10.0

STEP_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "title", "expect"],
    "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "title": {"type": "string", "description": "A few words for the user, e.g. 'Press 7'."},
        "element": {"type": "integer", "description": "Element number from the app's tree, with `label`."},
        "label": {"type": "string", "description": "The words after that number in the tree."},
        "at": {
            "type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2,
            "description": "Instead of `element`: a point in the app's latest screenshot, in its pixels.",
        },
        "text": {"type": "string", "description": "type: one line of text. key: a key or chord such as 'cmd+a'."},
        "direction": {"type": "string", "enum": list(DIRECTIONS)},
        "pages": {"type": "number", "description": f"scroll: pages, at most {MAX_PAGES:g}; default 1."},
        "seconds": {"type": "number", "description": f"wait: seconds, at most {MAX_WAIT:g}."},
        "risky": {"type": "boolean", "description": "True if it sends, submits, deletes, pays or is hard to undo."},
        "expect": {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind"],
            "properties": {
                "kind": {"type": "string", "enum": list(EXPECT_KINDS)},
                "text": {"type": "string", "description": "tree_text: exact text the tree will then contain."},
            },
        },
    },
}

TOOL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["app", "steps"],
    "properties": {
        "app": {"type": "string", "description": "The selector you passed to computer.app(...) to read this app."},
        "steps": {"type": "array", "items": STEP_SCHEMA, "minItems": 1, "maxItems": MAX_STEPS},
        "done": {"type": "boolean", "description": "True if the last step's tree_text check proves the task done."},
        "summary": {"type": "string", "description": "With done: one sentence for the user."},
    },
}

TOOL_DESCRIPTION = (
    "Carry out several steps in one app, in order, each checked on the app's own tree right after it; "
    "no model turn in between. Stops at the first step that fails its check, is refused or is risky, "
    "and reports which steps ran. The app keeps working in the background."
)

PROMPT_SECTION = f"""

## run_plan: several checked steps in one call

Besides computer_use you have `run_plan`. Once you have read an app's tree, give every step you can
already predict from it (pressing keys of a keypad, filling the fields of a form, a sequence of
buttons) as one `run_plan` call instead of one computer_use call per step. Stop the plan where the
screen will change in a way you cannot predict (a page loads, a menu or dialog opens).

- `app` is the exact selector you passed to computer.app(...); element numbers are that App's.
- Each step: `kind` ({", ".join(KINDS)}), `title`, and its place: `element` with `label` (the words
  after the number in the tree), or `at`, a point in the app's latest screenshot.
- `expect` is checked right after the step: `tree_text` with `text` (the tree will then contain
  exactly this text: a display value, a field's new value, a checkbox's new state; write enough of the
  line that it cannot match something already there, e.g. `text "84"`, not `84`), `screen_change`
  (the app's tree changes) or `none`. A click on a checkbox, switch or radio button needs `tree_text`.
- A step whose check fails ends the plan; you get the tree and what ran.
- Risky steps (send, submit, delete, pay, typing into a password field) are not run by run_plan:
  do them with computer_use, where the user is asked first.
- Set `done` (and `summary`) when the last step's `tree_text` check proves the task is complete:
  the task then ends without another turn.
"""

# Key chords that do something hard to take back, recognised from the chord alone, on any of the three
# desktops (PR #6's executor/risk.py, which had only the macOS chords). A plain Return that submits is not
# here: that needs the step's own risky flag or the gate's words.
_MODIFIERS = {
    "cmd": "super", "command": "super", "meta": "super", "super": "super", "win": "super",
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "opt": "alt", "shift": "shift",
}
_KEY_NAMES = {"enter": "return", "esc": "escape", "del": "delete", "backspace": "backspace"}
_RISKY_CHORDS = {
    "super+q": "quits the app",
    "super+w": "closes the window or tab",
    "super+alt+w": "closes all windows",
    "super+return": "sends (mail, chat)",
    "super+backspace": "deletes (moves to Trash, deletes a message or line)",
    "super+delete": "deletes (moves to Trash, deletes a message or line)",
    "super+shift+backspace": "empties the Trash",
    "super+alt+shift+backspace": "empties the Trash without asking",
    "super+shift+q": "logs out",
    "super+alt+shift+q": "logs out without asking",
    "super+ctrl+q": "locks the screen",
    "super+alt+escape": "opens Force Quit",
    "alt+f4": "closes the window",
    "ctrl+w": "closes the window or tab",
    "ctrl+q": "quits the app",
    "ctrl+return": "sends (mail, chat)",
    "shift+delete": "deletes without the Recycle Bin",
}
_ORDER = ("super", "ctrl", "alt", "shift")


class InvalidStep(ValueError):
    """A step that cannot run as written; the message says what to change."""


@dataclass(frozen=True)
class Expect:
    kind: str = "none"
    text: str | None = None

    def describe(self) -> str:
        return f"tree shows {self.text!r}" if self.kind == "tree_text" else self.kind


@dataclass(frozen=True)
class Step:
    kind: str
    title: str
    expect: Expect
    element: int | None = None
    label: str | None = None
    at: tuple[float, float] | None = None
    text: str | None = None
    direction: str | None = None
    pages: float = 1.0
    seconds: float = 0.0
    risky: bool = False

    def risk(self) -> str | None:
        """Why this step needs the user's yes before it runs, or None."""
        if self.risky:
            return "marked risky"
        if self.kind == "key" and self.text:
            return risky_chord(self.text)
        return None


@dataclass(frozen=True)
class Plan:
    app: str
    steps: tuple[Step, ...]
    cut: str  # why the steps after these were dropped, or ""
    done: bool
    summary: str


def normalize_chord(chord: str) -> str:
    """'Cmd+Shift+T' -> 'super+shift+t': modifiers in a fixed order, the key last, all lower case."""
    text = chord.strip()
    parts = [p.strip() for p in text.split("+")]
    if text.endswith("++"):
        parts = parts[:-2] + ["+"]
    *mods, key = parts
    if not key:
        raise ValueError(f"empty key in {chord!r}")
    try:
        names = {_MODIFIERS[m.lower()] for m in mods}
    except KeyError as error:
        raise ValueError(f"unknown modifier {error.args[0]!r} in {chord!r}") from None
    key = key.lower()
    return "+".join([m for m in _ORDER if m in names] + [_KEY_NAMES.get(key, key)])


def risky_chord(chord: str) -> str | None:
    try:
        name = normalize_chord(chord)
    except ValueError:
        return None
    why = _RISKY_CHORDS.get(name)
    return None if why is None else f"key {name} {why}"


# ---- the tree ------------------------------------------------------------------------------------

# An element number: at the start of a (tab-indented) line, maybe after a "Region: "-style prefix, or after
# " | " inside an "Elements [...]" line; always followed by a space.
_ID = re.compile(r"(?:^\t*(?:[A-Za-z][A-Za-z ]*: )?|\| )(\d+)(?= )")
_SECRET = re.compile(r"Protected: true|安全文本栏|secure text|password", re.IGNORECASE)
_TOGGLE = re.compile(
    r"(?:^|\s)\[[ xX✓-]?\](?:\s|$)|开关按钮|复选框|单选按钮|切换|\b(?:check ?box|switch|toggle|radio)\b", re.IGNORECASE
)


def tree_elements(tree: str) -> frozenset[int]:
    """The element numbers a tree shows."""
    found = set()
    for line in tree.splitlines():
        for part in line.split(" | ") if " | " in line else [line]:
            match = _ID.match(part) or _ID.match("| " + part.lstrip("\t"))
            if match:
                found.add(int(match.group(1)))
    return frozenset(found)


def element_line(tree: str, number: int) -> str:
    match = re.search(rf"(?m)^.*(?:^|\t|: |\| ){number} [^|\n]*", tree)
    return match.group(0).strip() if match else ""


def element_label(tree: str, number: int) -> str:
    """The words the tree shows after an element's number, up to the next element on that line."""
    match = re.search(rf"(?m)(?:^|\t|: |\| ){number} ([^|\n]*)", tree)
    return match.group(1).strip() if match else ""


def is_secret_field(tree: str, number: int | None) -> bool:
    return number is not None and bool(_SECRET.search(element_line(tree, number)))


def is_toggle(tree: str, number: int | None) -> bool:
    """Whether the tree shows this element as a control that flips on each click (checkbox, switch, radio)."""
    if number is None:
        return False
    line = element_line(tree, number)
    if not line:
        return False
    return bool(_TOGGLE.search(line.split(f"{number} ", 1)[-1].split(",", 1)[0]))


# ---- labels (PR #6, fixes/keepers 5108172) --------------------------------------------------------

# What the tree writes after an element's name and inside its role: not part of the name.
_STATE = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
_TAIL = re.compile(
    r",\s*(?:Secondary )?Actions?:.*$|,\s*(?:Value|Placeholder|Help|Description|Minimum|Maximum|"
    r"Protected|URL|Labels for|Position)\b.*$",
    re.IGNORECASE,
)
# Role words written for a role the tree names in the app's language or another way.
_ROLES = (
    {"text field", "textfield", "text box", "text-input", "text input", "文本栏", "文本框", "安全文本栏", "search field"},
    {"button", "按钮", "push button"},
    {"checkbox", "check box", "复选框", "toggle", "toggle button", "开关按钮", "switch"},
    {"link", "链接"},
)


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("‎", "")).strip().casefold()


def _name(text: str, number: str | None = None) -> str:
    """A label with the tree's states, attributes and (inside a longer label) the element's own number taken out."""
    text = _TAIL.sub("", _STATE.sub(" ", text.replace("‎", "")))
    words = _plain(text).split(" ")
    if number is not None and len(words) > 2 and number in words[:-1]:
        words.remove(number)  # "button 30 Submit" for element 30; never the last word ("button 9" is the key 9)
    return " ".join(w for w in words if w)


def _role_group(words: str) -> int | None:
    return next((i for i, group in enumerate(_ROLES) if words in group), None)


def _within(part: str, whole: str) -> bool:
    """``part`` inside ``whole``: as whole words where digits are involved ("1" is not in "button 12")."""
    if not any(c.isdigit() for c in part):
        return part in whole
    p, w = part.split(" "), whole.split(" ")
    return any(w[i : i + len(p)] == p for i in range(len(w) - len(p) + 1))


def labels_match(label: str, shown: str, number: str | None = None) -> bool:
    """Whether the label the model gave and the one the tree shows name the same element.

    The check exists for one mistake: a label's digits taken for an element number ("7" for the key
    7, which is element 9). So names must agree; what may differ is the tree's states in brackets,
    its attributes after a comma, the element's own number written into the label, and the role
    word (translated, or given alone: "text field" for "文本栏 (text-input) Name")."""
    want, have = _name(label, number), _name(shown)
    if not want or not have:
        return True
    if _within(want, have) or _within(have, want):
        return True
    if " " in want and " " in have and want.split(" ", 1)[1] == have.split(" ", 1)[1]:
        return True  # same name, role word translated
    group = _role_group(want)
    if group is not None:  # only a role: it must be this element's role
        roles = {have.split(" ", 1)[0]} | {_plain(x) for m in _STATE.findall(shown) for x in m.strip("()[]").split(",")}
        return any(_role_group(r) == group for r in roles)
    return False


# ---- reading a plan ------------------------------------------------------------------------------


def _text(data: dict, name: str) -> str | None:
    value = data.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidStep(f"{name} must be a string")
    return value.strip() or None


def _number(data: dict, name: str) -> float | None:
    value = data.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InvalidStep(f"{name} must be a number")
    return float(value)


def read_step(data: object, tree: str | None) -> Step:
    """One step of the tool input, checked against the app's tree when steps name elements."""
    if not isinstance(data, dict):
        raise InvalidStep("a step must be an object")
    unknown = set(data) - set(STEP_SCHEMA["properties"])
    if unknown:
        raise InvalidStep(f"unknown fields {sorted(unknown)}")
    kind = data.get("kind")
    if kind not in KINDS:
        raise InvalidStep(f"kind must be one of {list(KINDS)}")
    title = _text(data, "title") or kind
    element = data.get("element")
    if element is not None and (isinstance(element, bool) or not isinstance(element, int) or element < 0):
        raise InvalidStep("element must be a whole number from the tree")
    label, text, direction = _text(data, "label"), _text(data, "text"), _text(data, "direction")
    at = data.get("at")
    if at is not None:
        if not isinstance(at, (list, tuple)) or len(at) != 2:
            raise InvalidStep("at must be [x, y]")
        at = (_number({"x": at[0]}, "x"), _number({"y": at[1]}, "y"))
        if at[0] < 0 or at[1] < 0:
            raise InvalidStep("at must be a point inside the screenshot")
    risky = data.get("risky", False)
    if not isinstance(risky, bool):
        raise InvalidStep("risky must be true or false")
    expect = _expect(data.get("expect"))
    if kind in ("click", "double_click") and (element is None) == (at is None):
        raise InvalidStep(f"{kind} needs exactly one of element or at")
    if kind == "scroll" and (element is None) == (at is None):
        raise InvalidStep("scroll needs exactly one of element or at")
    if kind in ("key", "wait") and at is not None:
        raise InvalidStep(f"{kind} takes no at")
    if kind == "type" and at is not None:
        raise InvalidStep("type goes to an element or to the app's focused field, not to a point")
    if kind in ("type", "key") and not text:
        raise InvalidStep(f"{kind} needs text")
    if kind == "type" and any(ord(c) < 32 for c in data["text"]):
        raise InvalidStep("type text must be one line; press Return with a key step")
    if kind == "scroll" and direction not in DIRECTIONS:
        raise InvalidStep(f"scroll needs direction, one of {list(DIRECTIONS)}")
    pages = _number(data, "pages") or 1.0
    if kind == "scroll" and not 0 < pages <= MAX_PAGES:
        raise InvalidStep(f"pages must be in (0, {MAX_PAGES:g}]")
    seconds = _number(data, "seconds") or 0.0
    if kind == "wait" and (element is not None or not 0 < seconds <= MAX_WAIT):
        raise InvalidStep(f"wait takes no element and needs seconds in (0, {MAX_WAIT:g}]")
    if element is not None:
        _check_element(element, label, tree)
    if kind in ("click", "double_click") and tree is not None and is_toggle(tree, element) and expect.kind != "tree_text":
        raise InvalidStep("a click on a checkbox, switch or radio button flips it each time: check it with tree_text "
                          "showing its new state")
    if kind == "type" and tree is not None and is_secret_field(tree, element):
        risky = True  # the user's policy: a password is typed only after the user said yes (gate.py)
    return Step(kind, title, expect, element, label, at, text, direction, pages, seconds, risky)


def _expect(data: object) -> Expect:
    if not isinstance(data, dict) or data.get("kind") not in EXPECT_KINDS:
        raise InvalidStep(f"expect.kind must be one of {list(EXPECT_KINDS)}")
    text = data.get("text")
    if data["kind"] == "tree_text":
        if not isinstance(text, str) or not text.strip():
            raise InvalidStep("tree_text needs text")
        return Expect("tree_text", text.strip())
    return Expect(data["kind"])


def _check_element(element: int, label: str | None, tree: str | None) -> None:
    if not label:
        raise InvalidStep("give `label` with `element`: the words after its number in the tree")
    if tree is None:
        return
    if element not in tree_elements(tree):
        raise InvalidStep(f"element {element} is not in the app's tree now; read the app again")
    shown = element_label(tree, element)
    if shown and not labels_match(label, shown, str(element)):
        raise InvalidStep(f"element {element} is {shown!r} in the tree, not {label!r}; find {label!r} in the tree and "
                          "use the number written in front of it")


def names_elements(data: object) -> bool:
    """Whether a tool input has steps that name elements, which are checked against a fresh tree."""
    steps = data.get("steps") if isinstance(data, dict) else None
    return isinstance(steps, list) and any(isinstance(s, dict) and s.get("element") is not None for s in steps)


def read_plan(data: object, tree: str | None) -> Plan:
    """The plan in a tool input: every step is checked; the valid ones before the first invalid one run."""
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            raise InvalidStep("the arguments must be one JSON object") from None
    if not isinstance(data, dict):
        raise InvalidStep("the arguments must be one object")
    app = data.get("app")
    if not isinstance(app, str) or not app.strip():
        raise InvalidStep("app must be the selector you passed to computer.app(...)")
    raw = data.get("steps")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STEPS:
        raise InvalidStep(f"steps must be a list of 1 to {MAX_STEPS} steps")
    done = data.get("done") is True
    summary = data.get("summary") if isinstance(data.get("summary"), str) else ""
    steps, cut = [], ""
    for number, item in enumerate(raw, 1):
        try:
            steps.append(read_step(item, tree))
        except InvalidStep as error:
            cut = f"step {number} was invalid ({error}); it and the steps after it were not run"
            break
    if not steps:
        raise InvalidStep(cut.replace(" it and the steps after it were not run", " nothing was run"))
    return Plan(app.strip(), tuple(steps), cut, done and not cut, summary.strip())


# ---- the code each step runs ---------------------------------------------------------------------


def app_handle(app: str) -> str:
    """``computer.app("<app>")``, the one form Private mode lets through."""
    return f"computer.app({json.dumps(app, ensure_ascii=False)})"


def _place(app: str, step: Step) -> str:
    return f"{app_handle(app)}.element({step.element})" if step.element is not None else app_handle(app)


def _at(step: Step) -> str:
    x, y = step.at
    return f"at=({x:g}, {y:g})"


def step_code(app: str, step: Step) -> str | None:
    """The SDK code that carries out this step through the app's object input; None for a wait."""
    target = _place(app, step)
    match step.kind:
        case "click":
            return f"{target}.click()" if step.element is not None else f"{target}.click({_at(step)})"
        case "double_click":
            option = "ClickOption(count=2)"
            return f"{target}.click({option})" if step.element is not None else f"{target}.click({option}, {_at(step)})"
        case "type":
            return f"{target}.type_text({json.dumps(step.text, ensure_ascii=False)})"
        case "key":
            return f"{target}.press_key({json.dumps(step.text, ensure_ascii=False)})"
        case "scroll":
            where = "" if step.element is not None else f", {_at(step)}"
            return f"{target}.scroll({json.dumps(step.direction)}{where}, pages={step.pages:g})"
    return None


def read_code(app: str) -> str:
    return f"{app_handle(app)}.read(view=\"tree\")"
