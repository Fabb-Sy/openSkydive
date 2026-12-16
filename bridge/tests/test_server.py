import asyncio
import json

from openskydive_bridge.fake_agent import FakeAgent
from openskydive_bridge.server import serve
from openskydive_bridge.scope import EveryApp
from openskydive_bridge.session import Session

START = '{"dir":"command","type":"start","task":"t1","text":"Export this report as a PDF","mode":"act"}\n'
EOF_LINE = ""


class Pipe:
    """Lines arriving over time, as they do on stdin; an empty line is the end."""

    def __init__(self):
        self._lines = asyncio.Queue()

    def write(self, line):
        self._lines.put_nowait(line)

    async def read_line(self):
        return await self._lines.get()


async def serving(agent):
    pipe, events = Pipe(), []
    session = Session(agent, events.append, scope=EveryApp())
    return pipe, events, asyncio.create_task(serve(pipe.read_line, session))


async def until(condition):
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.001)


async def test_a_command_line_is_carried_out():
    pipe, events, server = await serving(FakeAgent([("Reading the window", "app.read()")]))
    pipe.write(START)
    await until(lambda: events and events[-1].type == "done")
    pipe.write(EOF_LINE)
    await server


async def test_lines_that_are_not_commands_are_skipped():
    pipe, events, server = await serving(FakeAgent([]))
    for line in ("not json\n", "\n", '{"dir":"command","type":"teleport"}\n', START):
        pipe.write(line)
    await until(lambda: events and events[-1].type == "done")
    pipe.write(EOF_LINE)
    await server
    assert [e.type for e in events] == ["thinking", "done"]


async def test_a_skipped_line_is_logged_without_its_contents(caplog):
    pipe, events, server = await serving(FakeAgent([]))
    pipe.write('{"secret":"hunter2"}\n')
    pipe.write(EOF_LINE)
    await server
    assert "Ignored" in caplog.text and "hunter2" not in caplog.text


async def test_the_end_of_input_stops_a_running_task_and_returns():
    pipe, events, server = await serving(FakeAgent([("Reading the window", "app.read()")], step_delay=30))
    pipe.write(START)
    await until(lambda: len(events) == 2)
    pipe.write(EOF_LINE)
    await asyncio.wait_for(server, 2)
    assert events[-1].type == "stopped"


async def test_a_command_that_blows_up_does_not_end_the_bridge(caplog):
    class Broken:
        handled = 0

        async def handle(self, command):
            self.handled += 1
            raise RuntimeError("boom")

        async def close(self):
            pass

    pipe, session = Pipe(), Broken()
    for line in (START, START, EOF_LINE):
        pipe.write(line)
    await serve(pipe.read_line, session)
    assert session.handled == 2 and "RuntimeError" in caplog.text
