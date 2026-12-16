"""Decides whether one tool call may run, must be confirmed, or is refused."""

import ast
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .protocol import MODES
from .scope import Scope

# Methods of the computer-use SDK that send input or change an application.
_INPUT_CALL = re.compile(
    r"\.(?:click|double_click|right_click|drag|begin_drag|drag_point|release|move_to|move_and_observe"
    r"|scroll|paste|type_text|press_key|perform_action|invoke|open_menu|close|close_window|focus"
    r"|reopen|create)\s*\("
)

# Words that name something hard to take back or private.
_RISKY = re.compile(
    r"\b(?:send(?:s|ing)?|delet(?:e|es|ing)|remov(?:e|es|ing)|eras(?:e|es|ing)|empt(?:y|ies|ying)"
    r"|pay(?:s|ing)?|purchas(?:e|es|ing)|buy(?:s|ing)?|submit(?:s|ting)?|transfer(?:s|ring)?"
    r"|publish(?:es|ing)?|post(?:s|ing)?|password|passcode)\b",
    re.IGNORECASE,
)


_PRESS_KEY = re.compile(r"\.press_key\s*\(")

# The computer-use SDK sends desktop-wide input (it moves your pointer, types into the app in
# front, and may bring another app forward) only through these methods of the Computer object,
# which the agent's code reaches as ``computer``. App, Window and Element calls of the same names
# go to one app in the background. A drag that Computer.begin_drag starts goes on in its gesture.
GLOBAL_INPUT_METHODS = frozenset(("click", "scroll", "drag", "begin_drag", "type_text", "press_key", "paste"))
_COMPUTER_NAMES = frozenset(("computer", "Computer"))
_GLOBAL_CALL = re.compile(
    r"\b(?:computer|Computer)\b[\s\S]{0,40}?\b(?:" + "|".join(sorted(GLOBAL_INPUT_METHODS)) + r")\b"
)


class Decision(Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    REFUSE = "refuse"


@dataclass(frozen=True)
class OutOfScope:
    """Private mode: the code could reach beyond the shared app, so it neither runs nor is shown."""

    note: str


def is_input(code: str) -> bool:
    """Whether this code sends input to the desktop, as opposed to only looking."""
    return bool(_INPUT_CALL.search(code)) or takes_over_input(code)


def takes_over_input(code: str) -> bool:
    """Whether this code uses your mouse and keyboard rather than one app's own input.

    It errs towards yes: any use of a global input method on ``computer``, on a name that
    holds it, or on a new Computer counts, called or not, and so does ``getattr`` on them.
    Code that does not parse is matched by text. Input it cannot see, such as a drag held
    over from an earlier step, is caught afterwards from the step's receipt.
    """
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return bool(_GLOBAL_CALL.search(code))
    names = _computer_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in GLOBAL_INPUT_METHODS and _is_computer(node.value, names):
            return True
        if _is_getattr_of_input(node, names):
            return True
    return False


def used_global_input(result: Any) -> bool:
    """Whether a step's result says input went to the whole desktop, whatever its code looked like.

    The SDK's receipts mark each input it sent with its transport; ``globalHID`` is the mouse and
    keyboard everyone shares. A failed step says so in words instead.
    """
    if isinstance(result, dict):
        if result.get("transport") == "globalHID" and result.get("state") in ("invoked", "possible"):
            return True
        return any(used_global_input(value) for value in result.values())
    if isinstance(result, (list, tuple)):
        return any(used_global_input(value) for value in result)
    if isinstance(result, str):
        return "A desktop input event was sent." in result or "A desktop input event may have been sent." in result
    return False


def _computer_names(tree: ast.AST) -> set[str]:
    """``computer`` and every plain name the code gives it, ``c = computer`` or ``with Computer() as c``."""
    names = set(_COMPUTER_NAMES)
    grew = True
    while grew:
        grew = False
        for node in ast.walk(tree):
            for target, value in _bindings(node):
                if isinstance(target, ast.Name) and target.id not in names and _is_computer(value, names):
                    names.add(target.id)
                    grew = True
    return names


def _bindings(node: ast.AST):
    if isinstance(node, ast.Assign):
        for target in node.targets:
            yield target, node.value
    elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
        yield node.target, node.value
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            if item.optional_vars is not None:
                yield item.optional_vars, item.context_expr


def _is_computer(node: ast.AST, names: set[str]) -> bool:
    """The Computer object or class itself, or a new Computer; not something reached through it, such as an App."""
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, ast.Call):
        return isinstance(node.func, ast.Name) and node.func.id == "Computer"
    return False


def _is_getattr_of_input(node: ast.AST, names: set[str]) -> bool:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"):
        return False
    if len(node.args) < 2 or not _is_computer(node.args[0], names):
        return False
    attribute = node.args[1]
    if isinstance(attribute, ast.Constant) and isinstance(attribute.value, str):
        return attribute.value in GLOBAL_INPUT_METHODS
    return True  # a name chosen at run time may be any of them


def presses_keys(code: str) -> bool:
    """Whether this code presses keys, which may include the Esc the app holds while a task runs."""
    return bool(_PRESS_KEY.search(code))


def needs_confirmation(title: str, code: str) -> bool:
    """Whether the user should be asked before this call runs.

    Best effort: it reads the words the model chose for the step, not what is on screen.
    """
    if not is_input(code):
        return False
    return takes_over_input(code) or bool(_RISKY.search(title) or _RISKY.search(code))


class Gate:
    """The rule for one mode: act runs input, dry run and guide only look.

    ``confirm`` asks before steps that look risky or take over your mouse and keyboard;
    ``confirm_all`` asks before every input step.
    ``scope`` keeps every call, reads included, to the apps the user shares.
    """

    def __init__(self, mode: str, scope: Scope, confirm: bool = True, confirm_all: bool = False):
        if mode not in MODES:
            raise ValueError(f"Unknown mode: {mode}")
        self._mode = mode
        self._scope = scope
        self._confirm = confirm
        self._confirm_all = confirm_all

    @property
    def mode(self) -> str:
        return self._mode

    def check(self, title: str, code: str) -> Decision | OutOfScope:
        # Input never runs outside act mode, so it is shown as the plan or the guide whatever it reaches.
        if is_input(code) and self._mode != "act":
            return Decision.REFUSE
        outside = self._scope.refusal(code)
        if outside is not None:
            return OutOfScope(outside)
        if not is_input(code):
            return Decision.ALLOW
        if self._confirm_all or (self._confirm and needs_confirmation(title, code)):
            return Decision.CONFIRM
        return Decision.ALLOW
