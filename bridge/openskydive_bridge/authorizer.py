"""Answers the agent's question before each tool call: may this run?"""

YOU_MOVED = "Paused: you used the mouse or keyboard"

import asyncio
import logging
from typing import Any, Callable, Mapping

from .confirmation import TAKE_OVER_ALLOW, Confirmations, allow_label, question_for, take_over_question
from .foreground import Foreground
from .gate import Decision, Gate, OutOfScope, is_input, keys_to_front, presses_keys, takes_over_input, used_global_input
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
        self._holding = False  # a step took over and your app has not been brought back since
        self._give_back: int | None = None  # your app, in front before the first step that took over
        self._give_back_after_step = False  # paused while a step that took over was running

    async def __call__(self, title: str, code: str) -> str | None:
        """Why this call may not run, told to the model, or None once it may."""
        await self._unpaused.wait()
        decision = self._gate.check(title, code)
        match decision:
            case OutOfScope(note=note):
                self.give_back()
                return note
            case Decision.REFUSE:
                self.give_back()
                self._on_refused(title, code)
                return NOT_RUN[self._gate.mode]
        taking_over = takes_over_input(code)
        keys = taking_over and keys_to_front(code)
        if keys and not self._holding:
            return self._keys_not_run()
        if decision is Decision.CONFIRM and not await self._ask(title, taking_over, keys):
            self.give_back()
            return NOT_RUN[self._gate.mode]
        await self._unpaused.wait()
        if is_input(code):
            await self._hands_off_first()
        if keys and not self._holding:  # your app came back while this step waited
            return self._keys_not_run()
        if is_input(code) and not taking_over:
            self.give_back()
        if presses_keys(code):
            await self._run.keys.hold()
        if taking_over and not self._holding:
            self._holding, self._give_back = True, self._front()
        self._taking_over = taking_over
        self._on_allowed(title, code)
        return None

    def step_ended(self, kind: str, data: Mapping[str, Any]) -> None:
        """A step is over: note global input nobody asked about, and bring your app back if paused meanwhile.

        Your app is not brought back here otherwise: keys the next step types through ``computer``
        go to the app in front, which must still be the one the agent clicked.
        """
        if kind == "tool_result" and not self._taking_over and used_global_input(data.get("result")):
            log.warning("A step used the mouse and keyboard but was not recognised as doing so before it ran")
        self._taking_over = False
        if self._give_back_after_step:
            self.give_back()

    def paused(self) -> None:
        """The task is paused: bring your app back now, or when the step running ends if it took over."""
        if self._taking_over:
            self._give_back_after_step = True
        else:
            self.give_back()

    def give_back(self) -> None:
        """End the take-over: bring back the app you had in front before it, if another is there now."""
        app, self._give_back = self._give_back, None
        self._holding = self._give_back_after_step = False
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

    def _name(self, app: int | None) -> str | None:
        if app is None or self._foreground is None:
            return None
        try:
            return self._foreground.name(app)
        except (OSError, ValueError):
            return None

    def _keys_not_run(self) -> str:
        """Keys with nothing clicked by the agent to receive them would go to your app."""
        app = self._name(self._front())
        where = f"{app}, the app the user has in front" if app else "the app the user has in front"
        return (
            f"Not run: computer.type_text, press_key and paste type into the app in front, which is {where}. "
            "First click where the keys should go with computer.click(target=...), in this step or the one before."
        )

    async def _hands_off_first(self) -> None:
        """If you are using the mouse or keyboard, wait for Resume before the agent takes them."""
        if self._hands_off is None or not self._hands_off.user_active():
            return
        self.give_back()
        self._unpaused.clear()
        self._run.say("paused", reason=YOU_MOVED, resumable=True)
        await self._unpaused.wait()

    async def _ask(self, title: str, taking_over: bool, keys: bool) -> bool:
        request_id, answer = self._confirmations.open()
        if taking_over:
            question, allow = take_over_question(title, self._name(self._front()) if keys else None), TAKE_OVER_ALLOW
        else:
            question, allow = question_for(title), allow_label(title)
        self._run.say("confirm", id=request_id, question=question, allow=allow)
        return await answer
