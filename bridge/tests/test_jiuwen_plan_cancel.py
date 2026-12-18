"""A run_plan step is bounded as a computer_use call is (code_loop.limited): a stop or a pause during the step
cancels it and has the driver reset its worker, which is what ends the step's input (the MCP client sends the
driver no cancellation)."""

import asyncio

import pytest

from openskydive_bridge.arbiter import Arbiter, pause_button, resume_button, stop

from .jiuwen_stand_ins import Connection, ScriptedModel, text_reply, tool_reply
from .test_jiuwen_agent import CalculatorDriver, _agent, _press, needs_computer_use  # noqa: F401

RESET = "computer_use_reset"


class SlowClicks(Connection):
    """The Calculator, whose clicks take ``delay`` seconds; reads and resets answer at once."""

    def __init__(self, delay: float):
        super().__init__(CalculatorDriver())
        self.click_delay = delay
        self.clicking = asyncio.Event()

    async def call(self, name: str, inputs: dict):
        if name != RESET and ".click()" in inputs.get("code", ""):
            self.clicking.set()
            self.calls.append((name, dict(inputs)))
            await asyncio.sleep(self.click_delay)
            return await super().call(name, inputs)  # recorded twice: only resets and codes are counted here
        return await super().call(name, inputs)

    def resets(self) -> int:
        return sum(1 for name, _ in self.calls if name == RESET)


def _authorize(arbiter: Arbiter):
    async def allow(title, code, **options):
        return None

    async def may_look(code):
        return None

    allow.held = arbiter.held  # as the bridge's Authorizer: what code_loop.limited waits on
    allow.may_look = may_look
    return allow


def _plan_reply():
    return tool_reply(("run_plan", {"app": "Calculator", "steps": [_press(9, "7", "7"), _press(10, "8", "78")]}))


async def _run_until_clicking(agent, connection, arbiter):
    arbiter.begin(lambda *a, **k: None)
    run = asyncio.create_task(agent.run("Type 78", "pc", lambda kind, data: None, _authorize(arbiter)))
    await asyncio.wait_for(connection.clicking.wait(), 5)
    return run


@pytest.mark.parametrize("tool", ["computer_use", "run_plan"])
async def test_a_stop_during_a_step_resets_the_driver(needs_computer_use, tool):
    reply = _plan_reply() if tool == "run_plan" else tool_reply(
        ("computer_use", {"title": "Press 7", "code": 'computer.app("Calculator").element(9).click()'}))
    model = ScriptedModel([reply, text_reply("late")])
    connection, arbiter = SlowClicks(30.0), Arbiter()
    agent = _agent(model, connection)
    try:
        run = await _run_until_clicking(agent, connection, arbiter)
        arbiter.signal(stop())
        run.cancel()
        await asyncio.wait_for(asyncio.gather(run, return_exceptions=True), 5)
        assert connection.resets() == 1
    finally:
        await agent.close()
        model.close()


async def test_a_pause_during_a_plan_step_cuts_it_and_resets_the_driver(needs_computer_use):
    model = ScriptedModel([_plan_reply(), text_reply("Paused, over to you.")])
    connection, arbiter = SlowClicks(30.0), Arbiter()
    agent = _agent(model, connection)
    try:
        run = await _run_until_clicking(agent, connection, arbiter)
        arbiter.signal(pause_button("Paused"))
        await asyncio.sleep(0.2)
        assert connection.resets() == 1  # the click's input ends at the pause, not after the step's 120 s
        arbiter.signal(resume_button())
        assert await asyncio.wait_for(run, 5) == "Paused, over to you."
        clicks = [inputs["code"] for name, inputs in connection.calls if name != RESET and ".click()" in inputs["code"]]
        assert 'computer.app("Calculator").element(10).click()' not in clicks  # the plan ended at the cut step
    finally:
        await agent.close()
        model.close()
