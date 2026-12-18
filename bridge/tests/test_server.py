import asyncio
import json

from openskydive_bridge.fake_agent import FakeAgent
import threading

from openskydive_bridge.server import end_within, serve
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


class Stuck:
    """A session whose running task does not let go when the app goes away (seen on Windows: a task killed while
    it asked for a confirmation kept going and its close never returned, so the bridge outlived the app)."""

    async def handle(self, command):
        pass

    async def close(self):
        await asyncio.Event().wait()


async def test_the_end_of_input_arranges_the_bridges_end_even_when_the_session_does_not_let_go():
    pipe, ended = Pipe(), asyncio.Event()
    server = asyncio.create_task(serve(pipe.read_line, Stuck(), on_input_end=ended.set))
    pipe.write(START)
    pipe.write(EOF_LINE)
    await asyncio.wait_for(ended.wait(), 2)
    assert not server.done()  # still closing: what on_input_end arranged has to end the process
    server.cancel()


async def test_a_command_line_does_not_arrange_the_bridges_end():
    pipe, ended = Pipe(), []
    server = asyncio.create_task(serve(pipe.read_line, Stuck(), on_input_end=lambda: ended.append(1)))
    pipe.write(START)
    await asyncio.sleep(0.05)
    assert ended == []
    server.cancel()


def test_end_within_ends_the_process_when_closing_takes_too_long(caplog):
    exited = threading.Event()
    end_within(0.05, exit=lambda code: exited.set())
    assert exited.wait(2)
    assert "did not end within" in caplog.text


def test_end_within_leaves_a_close_that_finished_alone():
    exited = threading.Event()
    timer = end_within(0.05, exit=lambda code: exited.set())
    timer.cancel()
    assert not exited.wait(0.2)
