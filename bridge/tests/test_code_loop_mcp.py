"""A cut or stopped call reaches the driver: the computer-use connection (computer-use 8f79c0b) against a stand-in
MCP server whose ``computer_use`` runs a loop that goes on until ``computer_use_reset`` ends it, as the real
driver's worker does. Review 12-18: the MCP client sends the server no cancellation when the bridge stops waiting,
so before the bridge reset the driver, the loop went on after a cut, a pause and a stop.

Needs the computer-use agent (not installed in CI, which runs the bridge alone); no desktop and no model.
"""

import asyncio
import sys
from types import SimpleNamespace

import pytest

from openskydive_bridge import code_loop
from openskydive_bridge.arbiter import Arbiter, pause_button
from openskydive_bridge.real_agent import RealAgent

pytest.importorskip("computer_use_agent.connection")

SERVER = r'''
import anyio, sys
import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

COUNT = sys.argv[1]
server = Server("loop")
state = {"worker": None, "clicks": 0}

async def worker():
    while True:  # the model's `while True: app.click(...)`
        state["clicks"] += 1
        with open(COUNT, "w") as f:
            f.write(str(state["clicks"]))
        await anyio.sleep(0.01)

@server.list_tools()
async def tools():
    schema = {"type": "object"}
    return [types.Tool(name="computer_use", inputSchema=schema), types.Tool(name="computer_use_reset", inputSchema=schema)]

@server.call_tool()
async def call(name, arguments):
    import asyncio
    if name == "computer_use_reset":
        if state["worker"] is not None:
            state["worker"].cancel()  # the driver kills the worker process
        return [types.TextContent(type="text", text="Execution session reset.")]
    state["worker"] = asyncio.ensure_future(worker())
    try:
        await asyncio.shield(state["worker"])
    except asyncio.CancelledError:
        pass
    return [types.TextContent(type="text", text="ended")]

async def main():
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())

anyio.run(main)
'''


@pytest.fixture
async def connection(tmp_path):
    from computer_use_agent.config import McpConfig
    from computer_use_agent.connection import McpConnection

    script, count = tmp_path / "server.py", tmp_path / "clicks"
    script.write_text(SERVER)
    connected = McpConnection(McpConfig(command=sys.executable, args=(str(script), str(count))))
    await connected.start()
    connected.clicks = lambda: int(count.read_text() or 0) if count.exists() else 0
    yield connected
    await connected.close()


def agent_on(connection, held=None):
    """RealAgent's toolkit call (code_loop.limited inside), over the real connection."""
    agent = RealAgent({})
    agent._authorize = SimpleNamespace(held=held, may_look=None)
    toolkit = SimpleNamespace(call=lambda name, inputs: connection.call(name, inputs), connection=connection)
    agent._refresh_apps(toolkit)
    return toolkit


async def clicking_after(connection):
    before = connection.clicks()
    await asyncio.sleep(0.3)
    return connection.clicks() - before


async def until_clicking(connection):
    async with asyncio.timeout(5):
        while connection.clicks() < 5:
            await asyncio.sleep(0.01)


def tool_output(monkeypatch):
    from .test_code_loop import tool_output as stand_in

    stand_in(monkeypatch)


async def test_a_cut_call_stops_clicking_in_the_server(connection, monkeypatch):
    tool_output(monkeypatch)
    monkeypatch.setattr(code_loop, "INPUT_CALL_LIMIT", 0.3)
    toolkit = agent_on(connection)
    async with connection.activity_turn() as turn:
        out = await turn.run(toolkit.call("computer_use", {"code": "while True:\n    app.click(at=(1, 1))"}))
    assert out.success is False and out.error.startswith("Stopped after 0.3 s")
    assert connection.clicks() > 0 and await clicking_after(connection) == 0


async def test_a_pause_stops_clicking_in_the_server(connection, monkeypatch):
    tool_output(monkeypatch)
    arbiter = Arbiter()
    toolkit = agent_on(connection, arbiter.held)
    async with connection.activity_turn() as turn:
        running = asyncio.ensure_future(turn.run(toolkit.call("computer_use", {"code": "c = app.click\nc()"})))
        await until_clicking(connection)
        arbiter.signal(pause_button("Paused"))
        out = await asyncio.wait_for(running, 5)
    assert out.error == code_loop.PAUSED_NOTE and await clicking_after(connection) == 0


async def test_a_stop_stops_clicking_in_the_server(connection):
    toolkit = agent_on(connection)

    async def task():
        async with connection.activity_turn() as turn:
            await turn.run(toolkit.call("computer_use", {"code": "while True:\n    app.click(at=(1, 1))"}))

    running = asyncio.ensure_future(task())
    await until_clicking(connection)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert await clicking_after(connection) == 0
