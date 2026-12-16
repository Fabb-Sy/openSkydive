import asyncio
import time

from openskydive_bridge.agent_port import AgentPort
from openskydive_bridge.fake_agent import DEMO_SCRIPT, FakeAgent

SCRIPT = [("Reading the window", "app.read()"), ("Clicking Export", "app.element(3).click()")]


async def allow(title, code):
    return None


async def play(agent, authorize=allow):
    seen = []
    answer = await agent.run("Export this", "conv-1", lambda kind, data: seen.append((kind, data)), authorize)
    return answer, seen


def test_it_is_an_agent():
    assert isinstance(FakeAgent(SCRIPT), AgentPort)


async def test_each_allowed_call_is_announced_and_then_finished():
    _, seen = await play(FakeAgent(SCRIPT))
    assert seen == [
        ("tool_call", {"name": "computer_use", "arguments": {"code": "app.read()", "title": "Reading the window"}}),
        ("tool_result", {"name": "computer_use", "result": {}}),
        ("tool_call", {"name": "computer_use", "arguments": {"code": "app.element(3).click()", "title": "Clicking Export"}}),
        ("tool_result", {"name": "computer_use", "result": {}}),
    ]


async def test_permission_is_asked_before_a_call_is_announced():
    order = []

    async def authorize(title, code):
        order.append(("authorize", title))
        return None

    await FakeAgent(SCRIPT[:1]).run("x", "c", lambda kind, data: order.append((kind, data["name"])), authorize)
    assert order == [("authorize", "Reading the window"), ("tool_call", "computer_use"), ("tool_result", "computer_use")]


async def test_a_refused_call_is_not_made():
    async def only_reads(title, code):
        return None if code == "app.read()" else "Not run."

    _, seen = await play(FakeAgent(SCRIPT), only_reads)
    assert [data["arguments"]["title"] for kind, data in seen if kind == "tool_call"] == ["Reading the window"]


async def test_the_answer_says_how_much_was_done():
    answer, _ = await play(FakeAgent(SCRIPT))
    assert answer == "Finished all 2 steps"


async def test_the_answer_says_when_steps_were_left_out():
    async def only_reads(title, code):
        return None if code == "app.read()" else "Not run."

    answer, _ = await play(FakeAgent(SCRIPT), only_reads)
    assert answer == "Finished 1 of 2 steps"


async def test_each_step_takes_the_step_delay():
    started = time.monotonic()
    await play(FakeAgent(SCRIPT, step_delay=0.05))
    assert time.monotonic() - started >= 0.1


async def test_cancelling_the_task_stops_the_script():
    seen = []
    task = asyncio.create_task(FakeAgent(SCRIPT, step_delay=30).run("x", "c", lambda k, d: seen.append(k), allow))
    await asyncio.sleep(0.01)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled() and seen == ["tool_call"]


def test_the_demo_has_four_steps_with_short_titles():
    assert len(DEMO_SCRIPT) == 4 and all(len(title) <= 48 for title, _ in DEMO_SCRIPT)


async def test_closing_it_is_harmless():
    agent = FakeAgent(SCRIPT)
    await agent.close()
    assert (await play(agent))[0] == "Finished all 2 steps"
