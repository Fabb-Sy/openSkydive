"""The jiuwen agent: chosen only on request, assembled without history rewrites, gated and stoppable."""

import asyncio
import time

import pytest

from openskydive_bridge import __main__ as bridge_main
from openskydive_bridge.jiuwen_agent import JiuwenAgent, chosen
from openskydive_bridge.real_agent import RealAgent

from .jiuwen_stand_ins import Connection, ScriptedModel, text_reply, tool_reply

STOP_WITHIN = 1.0


def _args(argv=()):
    return bridge_main._arguments(list(argv))


def test_the_default_agent_stays_unless_jiuwen_is_chosen(monkeypatch):
    monkeypatch.delenv("OPENSKYDIVE_AGENT", raising=False)
    assert type(bridge_main._agent(_args())) is RealAgent
    for other in ("", "default", "fast", "jiuwenx"):
        monkeypatch.setenv("OPENSKYDIVE_AGENT", other)
        assert type(bridge_main._agent(_args())) is RealAgent
    monkeypatch.setenv("OPENSKYDIVE_AGENT", " Jiuwen ")
    assert type(bridge_main._agent(_args())) is JiuwenAgent
    assert chosen({"OPENSKYDIVE_AGENT": "jiuwen"}) and not chosen({})


def test_the_demo_ignores_the_choice(monkeypatch):
    monkeypatch.setenv("OPENSKYDIVE_AGENT", "jiuwen")
    assert type(bridge_main._agent(_args(argv=["--fake"]))).__name__ == "FakeAgent"


@pytest.fixture
def needs_computer_use():
    pytest.importorskip("computer_use_agent")
    pytest.importorskip("mcp")


def _agent(model: ScriptedModel, connection: Connection) -> JiuwenAgent:
    agent = JiuwenAgent(model.env)
    agent._build()
    agent._agent.toolkit.connection = connection
    return agent


async def _allow(title: str, code: str) -> str | None:
    return None


def _messages(request: dict) -> list:
    return request["messages"]


async def test_each_model_call_only_adds_to_the_one_before(needs_computer_use):
    """No rewrite inside a turn: every request starts with the whole previous request, unchanged."""
    tree = "Window 0: \"Calculator\"; computer.app('Calculator').read(window=0).\nTree: full\n" + "\t1 button 7\n" * 40
    model = ScriptedModel([
        tool_reply(("computer_use", {"title": "Look", "code": "app = computer.app('Calculator'); app.read()"})),
        tool_reply(("computer_use", {"title": "Look again", "code": "app.read()"})),
        tool_reply(("computer_use", {"title": "And again", "code": "app.read()"})),
        text_reply("It shows 7."),
    ])
    connection = Connection(lambda name, inputs: tree)
    agent = _agent(model, connection)
    try:
        answer = await agent.run("What does Calculator show?", "c1", lambda kind, data: None, _allow)
    finally:
        await agent.close()
        model.close()
    assert answer == "It shows 7."
    assert len(connection.calls) == 3
    assert len(model.requests) == 4
    for before, after in zip(model.requests, model.requests[1:]):
        assert _messages(after)[: len(_messages(before))] == _messages(before)
        assert len(_messages(after)) > len(_messages(before))


async def test_the_system_prompt_and_tools_are_computer_uses(needs_computer_use):
    from computer_use_agent.prompt import system_prompt

    model = ScriptedModel([text_reply("Nothing to do.")])
    agent = _agent(model, Connection())
    try:
        await agent.run("Say hello", "c2", lambda kind, data: None, _allow)
    finally:
        await agent.close()
        model.close()
    request = model.requests[0]
    system = "\n".join(m["content"] for m in request["messages"] if m["role"] == "system")
    assert system.startswith(system_prompt(routing=False)[:200])
    assert [t["function"]["name"] for t in request["tools"]] == ["computer_use", "computer_use_reset"]


async def test_a_refused_computer_use_call_never_reaches_the_driver(needs_computer_use):
    model = ScriptedModel([
        tool_reply(("computer_use", {"title": "Send the email", "code": "app.element(3).click()"})),
        text_reply("I did not send it."),
    ])
    connection = Connection()
    asked = []

    async def refuse(title: str, code: str) -> str:
        asked.append((title, code))
        return "Not run: the user chose Skip. Do something else, or finish."

    agent = _agent(model, connection)
    try:
        await agent.run("Send the email", "c3", lambda kind, data: None, refuse)
    finally:
        await agent.close()
        model.close()
    assert asked == [("Send the email", "app.element(3).click()")]
    assert connection.calls == []
    tool_messages = [m for m in _messages(model.requests[1]) if m["role"] == "tool"]
    assert "the user chose Skip" in tool_messages[-1]["content"]


async def _stopped_within(agent: JiuwenAgent, wait: float) -> float:
    run = asyncio.create_task(agent.run("Do it", "c4", lambda kind, data: None, _allow))
    await asyncio.sleep(wait)
    started = time.monotonic()
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    return time.monotonic() - started


async def test_a_stop_during_a_model_call_returns_within_a_second(needs_computer_use):
    model = ScriptedModel([text_reply("late")], delay=5.0)
    agent = _agent(model, Connection())
    try:
        assert await _stopped_within(agent, 0.5) < STOP_WITHIN
    finally:
        await agent.close()
        model.close()


async def test_a_stop_during_a_driver_call_returns_within_a_second(needs_computer_use):
    model = ScriptedModel([tool_reply(("computer_use", {"title": "Wait", "code": "app.read()"}))])
    connection = Connection(delay=5.0)
    agent = _agent(model, connection)
    try:
        assert await _stopped_within(agent, 0.5) < STOP_WITHIN
        assert len(connection.calls) == 1
    finally:
        await agent.close()
        model.close()


async def test_a_run_after_a_stop_still_works(needs_computer_use):
    model = ScriptedModel([text_reply("Fine."), text_reply("Fine.")])
    agent = _agent(model, Connection())
    try:
        model.delay = 5.0
        await _stopped_within(agent, 0.3)
        model.delay = 0.0
        assert await agent.run("Again", "c5", lambda kind, data: None, _allow) == "Fine."
    finally:
        await agent.close()
        model.close()
