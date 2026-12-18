"""computer_use code that could leave something acting after its call (code_check.py, code_loop.Worker).

The driver's SDK refuses commands once their call has ended (checked on the real driver 12-18), so what could
still act after a call is code that reaches the system without the SDK: a thread or another program it left
running, native calls, a module that sends input itself. Two things here: such code is not run (code_check), and
a pause or a stop between calls resets the driver's worker, which ends whatever an earlier call left in it
(code_loop.Worker).

The repros need no model: stand-in agents go through the real Session, Authorizer and Arbiter to stand-in drivers
whose worker keeps clicking until a reset kills it, as computer-use 8f79c0b's worker would run a thread the
model's code left behind.
"""

import asyncio
import time
from types import SimpleNamespace

import pytest

from openskydive_bridge.code_check import ALLOWED_MODULES, check
from openskydive_bridge.code_loop import Worker, loop_refusal
from openskydive_bridge.real_agent import RealAgent, screen

from .test_code_loop import BLUE_BOX, LoopAgent, LoopingDriver, tool_output
from .test_session import Overlay

THREAD = """import threading
def keep_clicking():
    while True:
        computer.click(at=(40, 40))
threading.Thread(target=keep_clicking).start()"""

# --- What is refused, with the line, the name and a fix -----------------------------------------------------


@pytest.mark.parametrize("code, line, said", [
    (THREAD, 1, "`import threading` is not allowed"),
    ("import subprocess\nsubprocess.Popen(['osascript', '-e', 'tell app \"X\" to activate'])", 1,
     "`import subprocess` is not allowed"),
    ("import os\nos.system('cliclick c:40,40 &')", 1, "`import os` is not allowed"),
    ("from ctypes import cdll\ncdll.LoadLibrary('ApplicationServices')", 1, "`from ctypes import ...` is not allowed"),
    ("import time, ctypes", 1, "`import ctypes` is not allowed"),
    ("import concurrent.futures as cf", 1, "`import concurrent.futures` is not allowed"),
    ("import asyncio\nasyncio.get_running_loop()", 1, "`import asyncio` is not allowed"),
    ("from . import x", 1, "`from . import ...` is not allowed"),
    ("import string\nstring.Formatter().get_field('0.click', [app], {})", 1, "`import string` is not allowed"),
    ("import functools", 1, "`import functools` is not allowed"),
    ("from PIL import Image\nImage.os.system('x')", 2, "`.os` is not allowed"),
    ("from PIL import Image\nImage.new('RGB', (1, 1)).show()", 2, "`.show` is not allowed"),
    ("from PIL import ImageShow", 1, "`from PIL import ImageShow` is not allowed"),
    ("import io\nio.open('/tmp/x', 'w')", 2, "`io.open` is not allowed"),
    ("from io import open", 1, "`from io import open` is not allowed"),
    ("import io\nm = io\nm.open('x')", 2, "the module `io` is used as a value"),
    ("x = 1\ngetattr(app, 'cl' + 'ick')(at=(1, 1))", 2, "`getattr` is not allowed"),
    ("exec('import os')", 1, "`exec` is not allowed"),
    ("eval('1')", 1, "`eval` is not allowed"),
    ("__import__('os')", 1, "the name `__import__` is not allowed"),
    ("__builtins__['open']", 1, "the name `__builtins__` is not allowed"),
    ("print.__self__", 1, "the private attribute `__self__` is not allowed"),
    ("computer._session", 1, "the private attribute `_session` is not allowed"),
    ("def g():\n    yield\ng().gi_frame.f_globals", 3, "`.gi_frame` is not allowed"),
    ("open('/tmp/x')", 1, "`open` is not allowed"),
    ("vars()", 1, "`vars` is not allowed"),
])
def test_code_that_could_act_past_the_sdk_is_not_run_and_the_note_says_where_and_how_to_fix_it(code, line, said):
    note = check(code)
    assert note is not None and note.startswith("Not run: this code uses what computer_use code may not use here.")
    assert f"line {line}: {said}: " in note and note.endswith("Change those lines and send the call again.")


def test_a_refused_import_lists_the_modules_that_may_be_imported():
    note = check("import os")
    assert "can import only " + ", ".join(ALLOWED_MODULES) + "; remove it" in note


def test_every_finding_is_told_at_once_in_line_order():
    note = check("import os\nimport sys\nx = getattr(app, 'click')")
    assert note.index("line 1: `import os`") < note.index("line 2: `import sys`") < note.index("line 3: `getattr`")


@pytest.mark.parametrize("code", [
    "import time\ntime.sleep(1)\nprint(app.read().text)",
    "import re\nprint(re.findall(r'\\d+', computer.app('Calculator').read().text))",
    "import io\nfrom PIL import Image\nimg = Image.open(io.BytesIO(data))\nprint(img.size)",
    "import PIL.Image\nprint(PIL.Image.new('RGB', (1, 1)).size)",
    "import json, math, collections, itertools, datetime, random\nprint(json.dumps({'a': math.pi}))",
    "from collections import Counter\nprint(Counter('abc'))",
    "from datetime import datetime as dt\nprint(dt.now())",
    "app = computer.app('Calculator')\napp.element(9).click()\nprint(app.read().text)",
    "for i in range(3):\n    app.scroll(direction='down')\n    print(app.read().text)",
    "try:\n    app.element(4).click()\nexcept ComputerUseError as e:\n    print(e)",
    "class Box:\n    def __init__(self, x):\n        self.x = x\nprint(Box(1).x)",
    "x = '{0.__class__}'.format(1)",  # text only: format gives back a string, not the object
    "print_image(captured_image_1)",
])
def test_ordinary_code_is_let_through(code):
    assert check(code) is None


@pytest.mark.parametrize("code, name", [
    ('computer.app("Google Chrome").watch_and_click(target="the blue square")', "watch_and_click"),
    ('app = computer.app("Board")\nawait app.locate("the red swatch")', "locate"),
    ('w = computer.app("Board").window(0)\nw.locate("x")', "locate"),
    ('for w in computer.app("Board").windows():\n    w.run_plan(steps=[])', "run_plan"),
    ("run_plan(app='Calculator', steps=[])", "run_plan"),
    ("locate('the red swatch')", "locate"),
])
def test_an_own_tool_called_on_the_sdk_or_by_its_bare_name_is_refused(code, name):
    """(review 12-18, #141) Still refused: the tool written as if the SDK had it."""
    assert f"`{name}` is a tool of its own" in check(code)


@pytest.mark.parametrize("code", [
    "def locate(text, lines):\n    return [l for l in lines if text in l]\nprint(locate('7', app.read().text.splitlines()))",
    "from re import search as locate\nprint(locate('7', 'x7'))",
    "class Finder:\n    def locate(self, text):\n        return text\nprint(Finder().locate('7'))",
    "board = Board()\nboard.locate('x')",
    "self.locate('x')",
])
def test_the_code_s_own_function_or_another_object_s_method_of_that_name_is_let_through(code):
    """(review 12-18, #141) locate is a common name: the code's own function, or a method of an object not reached
    from computer, is not the tool."""
    assert check(code) is None


def test_code_that_does_not_parse_is_left_to_the_driver():
    assert check("for (") is None


def test_an_own_tool_is_told_first_and_a_loop_last():
    assert "a tool of its own" in check("import os\ncomputer.app('X').watch_and_click(target='x')")
    assert check(BLUE_BOX) == loop_refusal(False)
    assert check(BLUE_BOX, offers_watch=True) == loop_refusal(True)
    assert check("import os\n" + BLUE_BOX).startswith("Not run: this code uses")


def test_the_code_is_parsed_once(monkeypatch):
    import ast

    parsed = []
    real = ast.parse
    monkeypatch.setattr(ast, "parse", lambda *args, **kw: parsed.append(1) or real(*args, **kw))
    check(BLUE_BOX)
    check("import time\napp.read()")
    assert parsed == [1, 1]


def test_the_check_takes_well_under_a_millisecond():
    """About the cost of a call: the same order as the checks it replaces (0.06 ms median before, 12-18)."""
    codes = [BLUE_BOX, THREAD, "import time\napp = computer.app('Calculator')\napp.element(9).click()"] * 50
    started_at = time.perf_counter()
    for code in codes:
        check(code)
    assert (time.perf_counter() - started_at) / len(codes) < 0.002


# --- Every path that runs the model's code checks it -----------------------------------------------------


async def test_repro_code_that_leaves_a_thread_clicking_is_not_run_by_the_default_agent(monkeypatch):
    """Before: the thread code was asked about and ran, and its thread kept clicking after the call with nothing
    of the bridge's in its way. Now it is not run."""
    tool_output(monkeypatch)
    driver = LoopingDriver(1.0)
    try:
        agent = LoopAgent(driver, THREAD)
        overlay = Overlay(agent, confirm=False)
        await overlay.start()
        await overlay.until("done")
        assert driver.clicks == 0 and agent.told.startswith("Not run: this code uses")
        assert "`import threading` is not allowed" in agent.told
    finally:
        driver.close()


async def test_screen_refuses_without_asking():
    asked = []

    async def authorize(title, code):
        asked.append(title)

    assert (await screen({"title": "Click", "code": THREAD}, authorize)).startswith("Not run")
    assert asked == []


async def test_a_driven_step_that_could_act_past_the_sdk_is_not_run():
    from .test_driving import Driven

    driven = Driven(confirm=False)
    await driven.begin()
    await driven.step(("Click", THREAD))
    answer = await driven.answered(1)
    assert answer.outcome == "not_run" and answer.note == check(THREAD)
    assert driven.desk.calls == []


# --- A pause or a stop between calls resets the worker -----------------------------------------------------


class LeftoverDriver:
    """Stands for the driver's worker after a call whose code left a thread clicking: the call returns at once,
    and the clicking goes on, one click every 5 ms, until a reset (computer_use_reset) kills the worker.
    ``blocks`` keeps the call itself running until a reset, as code that loops does."""

    def __init__(self, blocks=False):
        self.clicks, self.resets, self.calls, self.blocks, self._thread = 0, 0, 0, blocks, None

    async def _click(self):
        while True:
            self.clicks += 1
            await asyncio.sleep(0.005)

    async def call(self, name, inputs):
        self.calls += 1
        self._thread = asyncio.ensure_future(self._click())
        if self.blocks:
            await asyncio.shield(self._thread)
        return SimpleNamespace(success=True, data={"content": "started"}, error=None)

    async def connection_call(self, name, inputs):
        assert name == "computer_use_reset"
        self.resets += 1
        if self._thread is not None:
            self._thread.cancel()
        return SimpleNamespace(isError=False)

    async def settled(self):
        before = self.clicks
        await asyncio.sleep(0.05)
        return self.clicks - before

    def close(self):
        if self._thread is not None:
            self._thread.cancel()


class ThinkingAgent(RealAgent):
    """RealAgent's own run, with an agent whose reply makes one computer_use call and then thinks (a model call)
    until told to go on: the pause or stop comes between calls."""

    def __init__(self, driver, code="app.element(9).click()"):
        super().__init__({})
        self.driver, self.code, self.go_on = driver, code, asyncio.Event()
        toolkit = SimpleNamespace(call=driver.call, connection=SimpleNamespace(call=driver.connection_call))
        self._refresh_apps(toolkit)
        self._agent = SimpleNamespace(invoke=lambda inputs: self._invoke(toolkit))

    async def _invoke(self, toolkit):
        outcome = await screen({"title": "Click 9", "code": self.code}, self._authorize)
        call = toolkit.call("computer_use", outcome.arguments)
        if self.driver.blocks:
            asyncio.ensure_future(call)  # cut by the pause; the model's reply comes later
        else:
            await call
        await self.go_on.wait()  # the model thinks
        return {"output": "done"}


@pytest.fixture
def leftover():
    drivers = []

    def make(**options):
        drivers.append(LeftoverDriver(**options))
        return drivers[-1]

    yield make
    for driver in drivers:
        driver.close()


async def _clicking(driver):
    async with asyncio.timeout(1):
        while driver.clicks < 5:
            await asyncio.sleep(0.005)


async def test_repro_a_pause_between_calls_ends_what_a_call_left_clicking(leftover, monkeypatch):
    """Before: a pause only held the next call; what the last call left running clicked on through it. Now the
    pause resets the driver's worker."""
    tool_output(monkeypatch)
    driver = leftover()
    agent = ThinkingAgent(driver)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await _clicking(driver)
    await overlay.send("pause", task="t1")
    async with asyncio.timeout(1):
        while driver.resets < 1:
            await asyncio.sleep(0.005)
    assert await driver.settled() == 0
    # A resume, and a pause with nothing run in between: the worker is still fresh, so no second reset.
    await overlay.send("resume", task="t1")
    await overlay.send("pause", task="t1")
    await asyncio.sleep(0.05)
    assert driver.resets == 1
    agent.go_on.set()


async def test_repro_a_stop_between_calls_ends_what_a_call_left_clicking_and_does_not_wait_for_it(leftover,
                                                                                                   monkeypatch):
    tool_output(monkeypatch)
    driver = leftover()
    agent = ThinkingAgent(driver)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await _clicking(driver)
    stopped_at = time.monotonic()
    await overlay.send("stop", task="t1")
    await overlay.until("stopped")
    assert time.monotonic() - stopped_at < 0.5
    async with asyncio.timeout(1):
        while driver.resets < 1:
            await asyncio.sleep(0.005)
    assert await driver.settled() == 0


async def test_a_pause_during_a_call_resets_the_worker_once(leftover, monkeypatch):
    """The call under way is cut and reset by code_loop.limited; the pause's own reset is not sent as well."""
    tool_output(monkeypatch)
    driver = leftover(blocks=True)
    agent = ThinkingAgent(driver)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await _clicking(driver)
    await overlay.send("pause", task="t1")
    async with asyncio.timeout(1):
        while driver.resets < 1:
            await asyncio.sleep(0.005)
    await asyncio.sleep(0.05)
    assert driver.resets == 1 and await driver.settled() == 0
    agent.go_on.set()


async def test_a_call_that_ends_as_usual_resets_nothing(leftover, monkeypatch):
    """The model's variables stay from call to call: only a pause or a stop costs them."""
    tool_output(monkeypatch)
    driver = leftover()
    agent = ThinkingAgent(driver)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await _clicking(driver)
    agent.go_on.set()
    await overlay.until("done")
    assert driver.resets == 0


async def test_a_driven_run_paused_between_steps_resets_the_desktop():
    from .test_driving import Desk, Driven

    class Resettable(Desk):
        resets = 0

        async def reset(self):
            Resettable.resets += 1
            return SimpleNamespace(isError=False)

    driven = Driven(Resettable(), confirm=False)
    await driven.begin()
    await driven.step(("Click", "app.element(9).click()"))
    await driven.answered(1)
    await driven.send("pause", task="t1")
    await driven.until(lambda: Resettable.resets == 1)
    await driven.send("resume", task="t1")
    await driven.send("stop", task="t1")
    await asyncio.sleep(0.05)
    assert Resettable.resets == 1  # nothing ran after the pause's reset


async def test_a_worker_without_a_reset_clears_nothing():
    worker = Worker()
    await worker.clear()
    worker.clear_soon()
    assert worker.resets is None
