"""Which agent the bridge drives: the computer-use one, unless the fast one is asked for.

OPENSKYDIVE_AGENT=fast chooses the fast agent (fast-agent/, macOS only); `computer-use` or nothing
keeps the existing one. A fast agent that cannot work here is not swapped for the other one; its
run fails and says why.
"""

import logging
import sys
from typing import Callable, Mapping

from .agent_port import AgentPort, Authorize, OnEvent
from .fast_agent import FastAgent, installed
from .openjiuwen_shapes import AgentFailed

log = logging.getLogger(__name__)

AGENT_VARIABLE = "OPENSKYDIVE_AGENT"
FAST = "fast"
COMPUTER_USE = "computer-use"
MACOS_ONLY = "The fast agent runs on macOS only"


class UnknownAgent(ValueError):
    def __init__(self, name: str):
        super().__init__(f"Unknown agent {name!r} in {AGENT_VARIABLE}. Choose {FAST} or {COMPUTER_USE}.")


def choose(env: Mapping[str, str], platform: str, fast_installed: bool) -> tuple[str, str]:
    """The agent's name and, in a few words, why it was chosen."""
    wanted = (env.get(AGENT_VARIABLE) or "").strip().lower()
    if wanted in (FAST, COMPUTER_USE):
        return wanted, f"{AGENT_VARIABLE} asks for it"
    if wanted:
        raise UnknownAgent(wanted)
    return COMPUTER_USE, f"{AGENT_VARIABLE} is not set"


class Unavailable:
    """Stands in for an agent that cannot work here: every run fails with the reason."""

    def __init__(self, reason: str):
        self._reason = reason

    async def run(self, query: str, conversation_id: str, on_event: OnEvent, authorize: Authorize) -> str:
        raise AgentFailed(self._reason)

    async def close(self) -> None:
        """Nothing to let go of."""


def build(
    env: Mapping[str, str], platform: str = sys.platform, fast_installed: Callable[[], bool] = installed
) -> AgentPort:
    try:
        name, why = choose(env, platform, fast_installed())
    except UnknownAgent as error:
        return Unavailable(str(error))
    log.info("Agent: %s (%s)", name, why)
    if name == FAST:
        return FastAgent(env) if platform == "darwin" else Unavailable(MACOS_ONLY)
    from .real_agent import RealAgent

    return RealAgent(env)
