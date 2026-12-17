"""The agent is built off the event loop: a pause, a stop and the watch for your input are heard during it.

On the desktop the first build took 3.2 s, and on the loop it held up everything else: a pause pressed
0.73 s into it took effect at 3.50 s. These builds are a blocking sleep, as long as the tests can afford.
"""

import asyncio
import threading
import time

import pytest

from openskydive_bridge.jiuwen_agent import JiuwenAgent
from openskydive_bridge.real_agent import RealAgent
from openskydive_bridge.run_log import VARIABLE as RUN_LOGS

from .test_session import Hands, Overlay, event

BUILD = 0.6  # seconds the stand-in build blocks its thread
TICK = 0.02


class Built:
    """What a build leaves: an agent whose run answers at once."""

    def __init__(self):
        self.invoked = 0

    async def invoke(self, inputs):
        self.invoked += 1
        return {"output": "Done."}

    async def close(self):
        pass


def slow(cls):
    """``cls`` with a build that blocks for ``BUILD`` seconds, counting its builds and where they ran."""

    class Slow(cls):
        def __init__(self, env=None):
            super().__init__(env or {RUN_LOGS: "off"})
            self.builds = 0
            self.threads = []
            self.fail_next = False

        def _build(self):
            self.builds += 1
            self.threads.append(threading.current_thread())
            time.sleep(BUILD)
            if self.fail_next:
                self.fail_next = False
                raise RuntimeError("build failed")
            self._agent = Built()
            return self._agent

    return Slow


AGENTS = [slow(RealAgent), slow(JiuwenAgent)]


async def _allow(title, code):
    return None


def _run(agent, conversation="c"):
    return asyncio.create_task(agent.run("Do it", conversation, lambda kind, data: None, _allow))


@pytest.mark.parametrize("cls", AGENTS)
async def test_the_loop_keeps_running_while_the_agent_is_built(cls):
    agent = cls()
    ticks = 0

    async def tick():
        nonlocal ticks
        while True:
            await asyncio.sleep(TICK)
            ticks += 1

    ticker = asyncio.create_task(tick())
    try:
        assert await _run(agent) == "Done."
    finally:
        ticker.cancel()
    assert agent.threads[0] is not threading.main_thread()
    assert ticks >= BUILD / TICK / 2  # the loop went on ticking through the build


@pytest.mark.parametrize("cls", AGENTS)
async def test_runs_during_and_after_the_build_share_one_agent(cls):
    agent = cls()
    first, second = _run(agent, "c1"), _run(agent, "c2")
    assert await asyncio.gather(first, second) == ["Done.", "Done."]
    assert await _run(agent, "c3") == "Done."
    assert agent.builds == 1 and agent._agent.invoked == 3


@pytest.mark.parametrize("cls", AGENTS)
async def test_a_stop_during_the_build_returns_at_once_and_the_next_run_uses_that_build(cls):
    agent = cls()
    run = _run(agent)
    await asyncio.sleep(BUILD / 4)
    stopped = time.monotonic()
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert time.monotonic() - stopped < BUILD / 4
    assert agent._agent is None or agent._building is not None  # never taken while half made
    assert await _run(agent) == "Done."
    assert agent.builds == 1 and agent._agent.invoked == 1  # the stopped run never reached the agent


@pytest.mark.parametrize("cls", AGENTS)
async def test_a_build_that_fails_is_tried_again_by_the_next_run(cls):
    agent = cls()
    agent.fail_next = True
    with pytest.raises(RuntimeError, match="build failed"):
        await _run(agent)
    assert agent._agent is None and agent._building is None
    assert await _run(agent) == "Done."
    assert agent.builds == 2


@pytest.mark.parametrize("cls", AGENTS)
async def test_closing_during_the_build_closes_what_it_builds(cls):
    agent = cls()
    run = _run(agent)
    await asyncio.sleep(BUILD / 4)
    run.cancel()
    await agent.close()
    assert agent._agent is None and agent._building is None


async def test_your_input_during_the_build_pauses_within_a_watch_tick():
    hands = Hands()
    overlay = Overlay(slow(RealAgent)(), confirm=False, hands_off=hands, watch_every=TICK)
    await overlay.start()
    await asyncio.sleep(BUILD / 4)
    hands.active = True
    moved = time.monotonic()
    await overlay.until("paused")
    assert time.monotonic() - moved < BUILD / 4
    assert overlay.of("paused") == [event("paused", reason="Paused: you used the mouse or keyboard", resumable=True)]
    await overlay.send("stop", task="t1")


async def test_pause_and_stop_during_the_build_take_effect_at_once():
    overlay = Overlay(slow(RealAgent)(), confirm=False)
    await overlay.start()
    await asyncio.sleep(BUILD / 4)
    pressed = time.monotonic()
    await overlay.send("pause", task="t1")
    assert overlay.of("paused") == [event("paused", reason="Paused", resumable=True)]
    await overlay.send("stop", task="t1")
    assert time.monotonic() - pressed < BUILD / 4
    assert overlay.of("stopped") and not overlay.of("done")
