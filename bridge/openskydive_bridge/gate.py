"""Decides whether one tool call may run, must be confirmed, or is refused."""

import re
from dataclasses import dataclass
from enum import Enum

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
    return bool(_INPUT_CALL.search(code))


def presses_keys(code: str) -> bool:
    """Whether this code presses keys, which may include the Esc the app holds while a task runs."""
    return bool(_PRESS_KEY.search(code))


def needs_confirmation(title: str, code: str) -> bool:
    """Whether the user should be asked before this call runs.

    Best effort: it reads the words the model chose for the step, not what is on screen.
    """
    return is_input(code) and bool(_RISKY.search(title) or _RISKY.search(code))


class Gate:
    """The rule for one mode: act runs input, dry run and guide only look.

    ``confirm`` asks before steps that look risky; ``confirm_all`` asks before every input step.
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
