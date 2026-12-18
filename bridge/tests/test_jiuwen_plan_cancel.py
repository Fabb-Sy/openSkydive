"""A run_plan step is bounded as a computer_use call is (code_loop.limited): a stop or a pause during the step
cancels it and has the driver reset its worker, which is what ends the step's input (the MCP client sends the
driver no cancellation)."""

import asyncio

import pytest

from openskydive_bridge.arbiter import Arbiter, pause_button, resume_button, stop

from .jiuwen_stand_ins import Connection, ScriptedModel, text_reply, tool_reply
from .test_jiuwen_agent import CalculatorDriver, _agent, _messages, _press, needs_computer_use  # noqa: F401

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
        told = str([m for m in _messages(model.requests[1]) if m["role"] == "tool"][0]["content"])
        assert "while this run_plan step ran" in told  # the plan's wording (plan_step=True), not computer_use's
        assert "send the rest of the plan again from this step" in told
    finally:
        await agent.close()
        model.close()


async def test_a_pause_between_plan_steps_through_the_real_session_holds_the_plan_and_resume_goes_on(needs_computer_use):
    """The bridge's own Session, Arbiter and Authorizer (not stand-ins): a pause that lands between two steps holds
    the plan before its next step; after the resume the plan reads the app again, finds it as it was, and goes on.
    The first step has no check, so the plan has no read of its own between the two clicks: the one there is the
    look after the resume (plan_runner._boundary, or ToolkitDesktop.act's HELD when the pause comes while asked)."""
    from .test_session import Overlay

    plan = tool_reply(("run_plan", {"app": "Calculator", "steps": [_press(9, "7"), _press(10, "8", "78")]}))
    model = ScriptedModel([plan, text_reply("Calculator shows 78.")])
    overlay = None
    paused = asyncio.Event()

    class PauseAfterTheFirstClick(Connection):
        async def call(self, name, inputs):
            reply = await super().call(name, inputs)
            if ".element(9).click()" in inputs.get("code", "") and not paused.is_set():
                paused.set()
                await overlay.send("pause", task="t1")  # the click has ended; the plan has not asked about step 2
            return reply

    connection = PauseAfterTheFirstClick(CalculatorDriver())
    agent = _agent(model, connection)
    overlay = Overlay(agent, confirm=False)
    try:
        await overlay.start()
        await asyncio.wait_for(paused.wait(), 5)
        await asyncio.sleep(0.3)
        clicks = lambda: [i["code"] for n, i in connection.calls if n != RESET and ".click()" in i["code"]]  # noqa: E731
        assert clicks() == ['computer.app("Calculator").element(9).click()']  # held while paused
        await overlay.send("resume", task="t1")
        await overlay.until("done")
        assert clicks() == ['computer.app("Calculator").element(9).click()',
                            'computer.app("Calculator").element(10).click()']
        codes = [i.get("code", "") for n, i in connection.calls if n != RESET]
        first, second = (codes.index(f'computer.app("Calculator").element({n}).click()') for n in (9, 10))
        assert any(".read(" in code for code in codes[first + 1:second])  # the app was read again after the resume
        assert sum(1 for n, _ in connection.calls if n == RESET) == 0  # nothing was in flight to cut
    finally:
        await overlay.session.close()
        await agent.close()
        model.close()
