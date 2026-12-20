"""What the overlay hears about one run of the agent."""

from typing import Any, Callable, Mapping

from .failure import reason_for
from .gate import is_input
from .hands import READY_TIMEOUT as HANDS_TIMEOUT, HandsHold
from .keys import READY_TIMEOUT, KeyHold
from .mapping import MAY_HAVE_CHANGED, EventMapper
from .pointer import Pointer
from .protocol import Event

NOTHING_CHANGED = "nothing changed"
# The agent's events that say a tool call is over, whichever way it went.
CALL_ENDED = ("tool_result", "tool_error", "tool_cancelled")


class Run:
    """One run for one task. It goes silent the moment it ends."""

    def __init__(
        self,
        task: str,
        emit: Callable[[Event], None],
        keys_timeout: float = READY_TIMEOUT,
        screen: tuple[float, float] | None = None,
        hands_timeout: float = HANDS_TIMEOUT,
    ):
        self.task = task
        self._emit = emit
        self.keys = KeyHold(self.say, keys_timeout)
        self.hands = HandsHold(task, lambda event: self._emit(event), lambda: not self.ended, hands_timeout)
        self._mapper = EventMapper(task)
        self._acted = False
        self._pointer = Pointer(screen)
        self._last_code = ""
        self.last_step: tuple[int, str] | None = None  # the newest step shown: its number and title (cloud voice's progress)
        self._last_spot: tuple[float, float] | None = None
        self.ended = False

    def say(self, kind: str, **fields: Any) -> None:
        if not self.ended:
            if kind == "steer" and fields.get("state") == "taken":
                self._last_spot = None  # the overlay drops the old guide: the same spot is a new step again
            self._emit(Event(kind, {"task": self.task, **fields}))

    def planned(self, title: str) -> None:
        """Show a step that is not being carried out."""
        if not self.ended:
            self._emit(self._mapper.dry_step(title))

    def guided(self, title: str, code: str = "") -> None:
        """Show a step for the user to do themselves, circled on screen where the agent can say where."""
        if self.ended:
            return
        spot = self._pointer.place(code)
        if spot is not None and spot == self._last_spot:
            return
        self._last_spot = spot
        self._emit(self._mapper.guide_step(title, at=spot))

    def pointed(self, title: str, code: str) -> None:
        """A call that runs but names a spot, such as a preview: in Guide mode, circle it as a step."""
        if self._pointer.place(code) is not None:
            self.guided(title, code)

    def heard(self, kind: str, data: Mapping[str, Any]) -> None:
        """Pass on one of the agent's own events; a failure among them ends the run."""
        if self.ended:
            return
        if kind == "steer_read":  # the agent's model has the new instruction (Steering.on_read)
            self.say("steer", state="read")
            return
        if kind == "tool_call":
            self._last_code = _code(data)
            self._acted = self._acted or sends_input(data)
        if kind == "tool_result":
            self._pointer.saw(self._last_code, data.get("result"))
        if kind in CALL_ENDED:
            self.keys.release()
        for event in self._mapper.map(kind, data):
            if event.type == "step":
                self.last_step = (event.fields.get("n", 0), event.fields.get("title", ""))
            self._emit(event)
            if event.type == "failed":
                self.ended = True
                return

    def done(self, summary: str) -> None:
        self._end("done", summary=summary, steps=self._mapper.steps)

    def failed(self, error: BaseException) -> None:
        detail = MAY_HAVE_CHANGED if self._acted else NOTHING_CHANGED
        self._end("failed", reason=reason_for(error), detail=detail)

    def stopped(self) -> None:
        self._end("stopped")

    def _end(self, kind: str, **fields: Any) -> None:
        self.keys.release()
        self.say(kind, **fields)
        self.ended = True


def _code(data: Mapping[str, Any]) -> str:
    arguments = data.get("arguments")
    code = arguments.get("code") if isinstance(arguments, Mapping) else None
    return code if isinstance(code, str) else ""


def sends_input(data: Mapping[str, Any]) -> bool:
    return is_input(_code(data))
