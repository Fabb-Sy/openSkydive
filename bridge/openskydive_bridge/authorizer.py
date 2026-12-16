"""Answers the agent's question before each tool call: may this run?"""

YOU_MOVED = "Paused: you used the mouse or keyboard"

import asyncio
from typing import Callable

from .confirmation import Confirmations, allow_label, question_for
from .gate import Decision, Gate, OutOfScope, is_input, presses_keys
from .hands_off import HandsOff
from .run import Run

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
    ):
        self._run = run
        self._gate = gate
        self._confirmations = confirmations
        self._unpaused = unpaused
        self._on_refused = on_refused
        self._on_allowed = on_allowed
        self._hands_off = hands_off

    async def __call__(self, title: str, code: str) -> str | None:
        """Why this call may not run, told to the model, or None once it may."""
        await self._unpaused.wait()
        match self._gate.check(title, code):
            case OutOfScope(note=note):
                return note
            case Decision.REFUSE:
                self._on_refused(title, code)
                return NOT_RUN[self._gate.mode]
            case Decision.CONFIRM if not await self._ask(title):
                return NOT_RUN[self._gate.mode]
        await self._unpaused.wait()
        if is_input(code):
            await self._hands_off_first()
        if presses_keys(code):
            await self._run.keys.hold()
        self._on_allowed(title, code)
        return None

    async def _hands_off_first(self) -> None:
        """If you are using the mouse or keyboard, wait for Resume before the agent takes them."""
        if self._hands_off is None or not self._hands_off.user_active():
            return
        self._unpaused.clear()
        self._run.say("paused", reason=YOU_MOVED, resumable=True)
        await self._unpaused.wait()

    async def _ask(self, title: str) -> bool:
        request_id, answer = self._confirmations.open()
        self._run.say("confirm", id=request_id, question=question_for(title), allow=allow_label(title))
        return await answer
