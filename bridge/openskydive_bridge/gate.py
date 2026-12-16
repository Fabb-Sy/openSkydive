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
# What code may take from Computer without being asked: its entry points that only look, mark a
# spot or hand out an App (computer.app, list_apps, list_windows, read, point, Computer.document).
# Anything else done with the object, such as passing it on or storing it, counts as taking over.
COMPUTER_LOOKS = frozenset(("app", "list_apps", "list_windows", "read", "point", "document"))
_COMPUTER_NAMES = frozenset(("computer", "Computer"))
_COMPUTER_WORD = re.compile(r"\b(?:computer|Computer)\b")
_LOOK_AFTER = re.compile(r"\s*\.\s*(?:" + "|".join(sorted(COMPUTER_LOOKS)) + r")\b")
# Ways to reach an object without naming it.
_INDIRECT = re.compile(
    r"\b(?:globals|locals|vars|eval|exec|compile|__import__|__getattribute__|import_module)\s*\(|__dict__|__builtins__|\bsys\.modules\b"
)
_METHOD_NAME = re.compile("|".join(sorted(GLOBAL_INPUT_METHODS)))
# The computer-use SDK's packages. Code that imports them can build its own Computer.
_SDK_PACKAGES = frozenset(
    ("computer_use", "computer_use_engine", "computer_use_agent", "computer_use_mcp", "interface_adapter", "os_adapter")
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
    """Whether this code may use your mouse and keyboard rather than one app's own input.

    It errs towards yes, because a page the agent reads may try to talk it into a way around
    the question. ``computer`` or ``Computer`` counts unless it is only used for one of
    COMPUTER_LOOKS, or given a plain name (``c = computer``, ``with Computer() as c``) that is
    held to the same rule. An attribute called ``computer`` or ``Computer`` on anything
    (``computer_use.Computer``) and a name an import gives them are held to it too. So a global
    input method counts however it is reached, and so does passing the object on, storing it,
    or ``getattr`` on it. Reaching objects without naming them (``globals()``, ``eval``, ...) or
    importing the SDK counts when a global input method's name is in the code.
    Code that does not parse is read as text.

    Best effort, not a security boundary: input it cannot see, such as a drag held over from an
    earlier step, is only noticed afterwards from the step's receipt (used_global_input).
    """
    if _INDIRECT.search(code) and _METHOD_NAME.search(code):
        return True
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return any(not _LOOK_AFTER.match(code, word.end()) for word in _COMPUTER_WORD.finditer(code))
    imported, objects, classes = _sdk_imports(tree)
    if imported and _METHOD_NAME.search(code):
        return True
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    names = _computer_names(tree, parents, objects | classes, classes)
    return any(
        _reference(node, names) is not None and not _harmless(node, parents, classes)
        for node in ast.walk(tree)
    )


def _sdk_imports(tree: ast.AST) -> tuple[bool, set[str], set[str]]:
    """Whether the code imports the SDK, and the names that import gives ``computer`` and ``Computer``."""
    imported, objects, classes = False, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported = imported or any(alias.name.split(".")[0] in _SDK_PACKAGES for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in _SDK_PACKAGES:
            imported = True
            for alias in node.names:
                if alias.name == "Computer":
                    classes.add(alias.asname or alias.name)
                elif alias.name == "computer":
                    objects.add(alias.asname or alias.name)
    return imported, objects, classes


def _reference(node: ast.AST, names: set[str]) -> str | None:
    """The name by which this node is the Computer object or class: ``computer``, an alias of it,
    or an attribute called ``computer`` or ``Computer`` on anything (``computer_use.Computer``)."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names:
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr in _COMPUTER_NAMES:
        return node.attr
    return None


def _computer_names(tree: ast.AST, parents: dict, imported: set[str], classes: set[str]) -> set[str]:
    """``computer``, ``Computer``, the names an import gives them, and every plain name the code gives the object."""
    names = set(_COMPUTER_NAMES) | imported
    grew = True
    while grew:
        grew = False
        for node in ast.walk(tree):
            if _reference(node, names) is not None:
                alias = _alias_bound(_object(node, parents, classes), parents)
                if alias is not None and alias not in names:
                    names.add(alias)
                    grew = True
    return names


def _object(node: ast.AST, parents: dict, classes: set[str]) -> ast.AST:
    """The expression that is the Computer object: the reference, or a call of the class (``Computer(...)``)."""
    parent = parents.get(node)
    called = isinstance(parent, ast.Call) and parent.func is node
    return parent if called and _is_class(node, classes) else node


def _is_class(node: ast.AST, classes: set[str]) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "Computer" or node.id in classes
    return isinstance(node, ast.Attribute) and node.attr == "Computer"


def _alias_bound(expression: ast.AST, parents: dict) -> str | None:
    """The plain name this expression is given, as in ``c = computer`` or ``with Computer() as c``."""
    parent = parents.get(expression)
    if isinstance(parent, ast.Assign) and parent.value is expression and len(parent.targets) == 1:
        target = parent.targets[0]
        return target.id if isinstance(target, ast.Name) else None
    if isinstance(parent, ast.withitem) and parent.context_expr is expression:
        target = parent.optional_vars
        return target.id if isinstance(target, ast.Name) else None
    return None


def _harmless(node: ast.AST, parents: dict, classes: set[str]) -> bool:
    expression = _object(node, parents, classes)
    parent = parents.get(expression)
    if isinstance(parent, ast.Attribute) and parent.value is expression:
        return parent.attr in COMPUTER_LOOKS
    return _alias_bound(expression, parents) is not None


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


_KEYS_TO_FRONT = re.compile(r"\.\s*(?:type_text|press_key|paste)\s*\(")
_POINTED = re.compile(r"\.\s*(?:click|drag|begin_drag)\s*\(")


def keys_to_front(code: str) -> bool:
    """Whether this code sends keys through ``computer`` with no click of its own to say where they go.

    Computer.type_text, press_key and paste type into the app in front, whichever it is; click,
    scroll, drag and begin_drag go to a point or element they are given. A click anywhere in the
    same code counts as saying where the keys go. Best effort, like takes_over_input.
    """
    return bool(_KEYS_TO_FRONT.search(code)) and not _POINTED.search(code) and takes_over_input(code)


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
