"""The action vocabulary shared by planners (which decide actions) and the executor (which runs them).

A planner emits one :class:`Action` per step. Where the action needs a place on screen, the
planner names it one of two ways: ``element`` (an identifier from the accessibility tree, when
the target is in the tree) or ``target`` (a plain description such as "the blue Send button",
which a click engine then locates from pixels). The executor only ever receives actions whose
place has been resolved to ``point`` or ``element``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Kind = Literal["click", "double_click", "type", "key", "scroll", "drag", "wait", "done", "ask"]

# Kinds that act at a place on screen.
POINTER_KINDS = frozenset({"click", "double_click", "scroll", "drag"})


@dataclass(frozen=True)
class Action:
    """One step.

    kind:     what to do.
    target:   description of where, to be located from pixels by a click engine.
    element:  accessibility-tree identifier of where, as given by the observation.
    point:    resolved place in global screen points (top-left origin).
    to_point: drag destination in global screen points; ``to_target`` is its description.
    text:     text to type (``type``), key chord such as "cmd+t" (``key``), the question
              (``ask``) or the summary (``done``).
    dx, dy:   scroll amount in lines; positive dy scrolls down.
    seconds:  how long to wait (``wait``).
    risky:    the planner's judgement that this step sends, deletes, pays, or is otherwise hard
              to undo. A risky action is never executed without the user's confirmation.
    reason:   one short sentence on why this step, for the log and the confirmation prompt.
    """

    kind: Kind
    target: str | None = None
    element: str | None = None
    point: tuple[float, float] | None = None
    to_target: str | None = None
    to_point: tuple[float, float] | None = None
    text: str | None = None
    dx: float = 0.0
    dy: float = 0.0
    seconds: float = 0.0
    risky: bool = False
    reason: str = ""

    def needs_place(self) -> bool:
        return self.kind in POINTER_KINDS

    def resolved(self) -> bool:
        if not self.needs_place():
            return True
        if self.point is None and self.element is None:
            return False
        if self.kind == "drag" and self.to_point is None:
            return False
        return True
