"""Answers the agent's question before each tool call: may this run?"""

YOU_MOVED = "Paused: you used the mouse or keyboard"

import asyncio
import logging
from typing import Any, Callable, Mapping

from .confirmation import TAKE_OVER_ALLOW, Confirmations, allow_label, question_for, take_over_question
from .foreground import Foreground
from .gate import Decision, Gate, OutOfScope, is_input, presses_keys, takes_over_input, used_global_input
from .hands_off import HandsOff
from .run import Run

log = logging.getLogger(__name__)

NOT_RUN = {
    "act": "Not run: the user chose Skip. Do something else, or finish.",
    "dry": "Not run: this is a dry run. The step was added to the plan shown to the user.",
    "guide": "Not run: the user is being guided. The step was shown to the user to do themselves.",
}


class Authorizer:
    """Applies the gate for one run, asking the user and honouring pause."""

    def __init__(
        self,
        run: Run,
        gate: Gate,
        confirmations: Confirmations,
        unpaused: asyncio.Event,
        *,
        on_refused: Callable[[str, str], None],
        on_allowed: Callable[[str, str], None] = lambda title, code: None,
        hands_off: HandsOff | None = None,
        foreground: Foreground | None = None,
    ):
        self._run = run
        self._gate = gate
        self._confirmations = confirmations
        self._unpaused = unpaused
        self._on_refused = on_refused
        self._on_allowed = on_allowed
        self._hands_off = hands_off
        self._foreground = foreground
        self._taking_over = False  # the step now running was let use the mouse and keyboard
        self._give_back: int | None = None  # the app to bring back to the front when it ends

    async def __call__(self, title: str, code: str) -> str | None:
        """Why this call may not run, told to the model, or None once it may."""
        await self._unpaused.wait()
        decision = self._gate.check(title, code)
        match decision:
            case OutOfScope(note=note):
                return note
            case Decision.REFUSE:
                self._on_refused(title, code)
                return NOT_RUN[self._gate.mode]
        taking_over = takes_over_input(code)
        in_front = self._front() if taking_over else None
        if decision is Decision.CONFIRM and not await self._ask(title, taking_over):
            return NOT_RUN[self._gate.mode]
        await self._unpaused.wait()
        if is_input(code):
            await self._hands_off_first()
        if presses_keys(code):
            await self._run.keys.hold()
        self._taking_over, self._give_back = taking_over, in_front
        self._on_allowed(title, code)
        return None

    def step_ended(self, kind: str, data: Mapping[str, Any]) -> None:
        """A step is over: bring your app back if it took over, and note global input nobody asked about."""
        if kind == "tool_result" and not self._taking_over and used_global_input(data.get("result")):
            log.warning("A step used the mouse and keyboard but was not recognised as doing so before it ran")
        self._taking_over = False
        self.give_back()

    def give_back(self) -> None:
        """Bring back the app that was in front before the step that took over, if another is there now."""
        app, self._give_back = self._give_back, None
        if app is None or self._foreground is None or self._front() == app:
            return
        try:
            brought = self._foreground.bring_back(app)
        except (OSError, ValueError):
            brought = False
        if not brought:
            log.info("Could not bring your app back to the front")

    def _front(self) -> int | None:
        if self._foreground is None:
            return None
        try:
            return self._foreground.front()
        except (OSError, ValueError):
            return None

    async def _hands_off_first(self) -> None:
        """If you are using the mouse or keyboard, wait for Resume before the agent takes them."""
        if self._hands_off is None or not self._hands_off.user_active():
            return
        self._unpaused.clear()
        self._run.say("paused", reason=YOU_MOVED, resumable=True)
        await self._unpaused.wait()

    async def _ask(self, title: str, taking_over: bool) -> bool:
        request_id, answer = self._confirmations.open()
        if taking_over:
            question, allow = take_over_question(title), TAKE_OVER_ALLOW
        else:
            question, allow = question_for(title), allow_label(title)
        self._run.say("confirm", id=request_id, question=question, allow=allow)
        return await answer
