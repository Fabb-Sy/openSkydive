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
# Input this soon after a start, a resume or an answer is the press that did it: the release of the key or
# button that sent it lands a few hundred ms after. Not longer: on a warm run the first step comes about a
# second after the start, and a press of yours in the grace is never counted, however long it is held to.
# At 2.0 s (12-16 22:23, calc_keypause) a key pressed 1.95 s after the start, while the model was thinking,
# paused nothing, and the plan ran to its end.
GRACE = 0.5
OWN_SLACK = 0.5  # input this close to one of the agent's own steps is the agent's

Idle = Callable[[], float | None]


class HandsOff:
    def __init__(self, idle: Idle | None, clock: Callable[[], float] = time.monotonic):
        self._idle = idle
        self._clock = clock
        self._ignore_until = float("-inf")
        self._own: list[tuple[float, float]] = []  # the agent's own input spans, oldest first
        self._acting_since: float | None = None

    def started(self) -> None:
        """A task began or was resumed: what was pressed to do that does not count."""
        self._ignore_until = self._clock() + GRACE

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
        self._own = [span for span in self._own if span[1] + OWN_SLACK >= oldest]

    def user_active(self) -> bool:
        self._forget_old()
        idle = self._read()
        if idle is None or idle >= ACTIVE_WITHIN:
            return False
        last_input = self._clock() - idle
        if last_input <= self._ignore_until:
            return False
        if any(start - OWN_SLACK <= last_input <= end + OWN_SLACK for start, end in self._own):
            return False
        if self._acting_since is not None and last_input >= self._acting_since - OWN_SLACK:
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
