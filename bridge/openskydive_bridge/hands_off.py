"""Tells whether you are using the mouse or keyboard, so the agent can pause before it acts.

The desktop says how long it has been since its last input, from anyone. Input that came from
sending the task or pressing Resume, or from the agent's own clicks, is not yours to count.

Every one of the agent's own input spans that recent input could still fall in is kept, not only the
last one: the desktop's last input may come from a step before the one that just ended (a step that
sends no input of its own, such as a click through the accessibility API, leaves the earlier step's
input as the last one), and that input is still the agent's.
"""

import logging
import time
from typing import Callable

log = logging.getLogger(__name__)

ACTIVE_WITHIN = 3.0  # input this recent means you are using the desktop
# Input within GRACE of a start, a resume or an answer may be the press that did it: the release of the key
# or button, then the pointer moving off it. Only input that follows on from it counts as that: each within
# CHAIN of the start or of input already taken for it. A press that comes on its own, after a gap, is yours
# (12-16 22:23, calc_keypause: with the whole 2 s ignored, a key pressed 1.95 s after the start, while the
# model was thinking, paused nothing, and the plan ran to its end). The desktop gives only its last input,
# so the chain is followed on every look the session makes (observe), busy or not.
GRACE = 2.0
CHAIN = 0.5
OWN_SLACK = 0.5  # input this close to one of the agent's own steps is the agent's

Idle = Callable[[], float | None]


class HandsOff:
    def __init__(
        self, idle: Idle | None, clock: Callable[[], float] = time.monotonic, *, own_slack: float = OWN_SLACK
    ):
        """``own_slack``: how close to one of the agent's own steps input still counts as the agent's.

        A loop that clicks more often than twice that apart needs a smaller one, or its spans cover
        all the time between its clicks and your input there is never counted.
        """
        self._idle = idle
        self._clock = clock
        self._slack = own_slack
        self._grace_until = float("-inf")
        self._chain_end = float("-inf")  # the latest input taken for the press that started or resumed
        self._own: list[tuple[float, float]] = []  # the agent's own input spans, oldest first
        self._acting_since: float | None = None

    def started(self) -> None:
        """A task began or was resumed: what was pressed to do that, and what follows on from it, does not count."""
        now = self._clock()
        self._grace_until, self._chain_end = now + GRACE, now

    def observe(self) -> None:
        """Follow the input that goes on from a start; the session calls this on every look, busy or not."""
        idle = self._read()
        if idle is not None:
            self._follows_start(self._clock() - idle)

    def _follows_start(self, last_input: float) -> bool:
        if last_input > self._grace_until or last_input - self._chain_end > CHAIN:
            return False
        self._chain_end = max(self._chain_end, last_input)
        return True

    def acting(self) -> None:
        """The agent is about to send input of its own."""
        self._acting_since = self._clock()

    def acted(self) -> None:
        """The agent's input is over."""
        if self._acting_since is not None:
            self._own.append((self._acting_since, self._clock()))
            self._acting_since = None
        self._forget_old()

    def _forget_old(self) -> None:
        """Drop spans that no input recent enough to count (ACTIVE_WITHIN) can fall in."""
        oldest = self._clock() - ACTIVE_WITHIN
        self._own = [span for span in self._own if span[1] + self._slack >= oldest]

    def user_active(self) -> bool:
        self._forget_old()
        idle = self._read()
        if idle is None or idle >= ACTIVE_WITHIN:
            return False
        last_input = self._clock() - idle
        if self._follows_start(last_input):
            return False
        if any(start - self._slack <= last_input <= end + self._slack for start, end in self._own):
            return False
        if self._acting_since is not None and last_input >= self._acting_since - self._slack:
            return False
        return True

    def _read(self) -> float | None:
        if self._idle is None:
            return None
        try:
            idle = self._idle()
        except (OSError, ValueError):
            return None
        return idle if isinstance(idle, (int, float)) and idle >= 0 else None


def desktop_idle() -> Idle | None:
    """Seconds since the last input on this desktop, or None where that cannot be read."""
    try:
        from computer_use_agent.activity import build_idle_probe
    except ModuleNotFoundError:
        return None
    probe = build_idle_probe()
    if probe is None:
        log.info("Cannot tell when the mouse or keyboard is used here; the agent will not pause for it")
    return probe
