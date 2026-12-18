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
from openskydive_bridge.code_loop import CLEARED_SAID, Worker, loop_refusal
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
    ("from PIL import Image\nImage.os.system('x')", 2, "`Image.os` is not allowed"),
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
    ("print.__self__", 1, "the attribute `__self__` is not allowed"),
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
    assert "can import only " + ", ".join(ALLOWED_MODULES) in note and note.count("remove it") == 1


def test_every_finding_is_told_at_once_in_line_order():
    note = check("import os\nimport sys\nx = getattr(app, name)")
    assert note.index("line 1: `import os`") < note.index("line 2: `import sys`") < note.index("line 3: `getattr`")


@pytest.mark.parametrize("code", [
    "import time\ntime.sleep(1)\nprint(app.read().text)",
    "import re\nprint(re.findall(r'\\d+', computer.app('Calculator').read().text))",
    "import io\nfrom PIL import Image\nimg = Image.open(io.BytesIO(data), formats=['PNG'])\nprint(img.size)",
    "import PIL.Image\nprint(PIL.Image.new('RGB', (1, 1)).size)",
    "import json, math, collections, itertools, datetime, random\nprint(json.dumps({'a': math.pi}))",
    "from collections import Counter\nprint(Counter('abc'))",
    "from datetime import datetime as dt\nprint(dt.now())",
    "app = computer.app('Calculator')\napp.element(9).click()\nprint(app.read().text)",
    "for i in range(3):\n    app.scroll(direction='down')\n    print(app.read().text)",
    "try:\n    app.element(4).click()\nexcept ComputerUseError as e:\n    print(e)",
    "x = '{0} and {name:>{width}}'.format(1, name='n', width=4)",  # the template only places its arguments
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


async def _until(check):
    async with asyncio.timeout(1):
        while not check():
            await asyncio.sleep(0.005)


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


async def test_calls_keep_the_variables_and_the_end_of_the_task_resets_once(leftover, monkeypatch):
    """The model's variables stay from call to call; what the task's code left running ends with the task (review
    12-18: it lived on until a later pause)."""
    tool_output(monkeypatch)
    driver = leftover()
    agent = ThinkingAgent(driver)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await _clicking(driver)
    assert driver.resets == 0
    agent.go_on.set()
    await overlay.until("done")
    await _until(lambda: driver.resets == 1)
    assert driver.resets == 1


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


async def test_repro_what_a_task_left_clicking_ends_with_the_task(leftover, monkeypatch):
    """Before (review 12-18): a task that ended as usual left the worker as it was, so what its code left running
    clicked on until a later pause or stop."""
    tool_output(monkeypatch)
    driver = leftover()
    agent = ThinkingAgent(driver)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await _clicking(driver)
    agent.go_on.set()
    await overlay.until("done")
    await _until(lambda: driver.resets == 1)
    assert await driver.settled() == 0


async def test_repro_a_stop_with_no_task_going_resets_the_worker(leftover, monkeypatch):
    """Before: with no task going, Stop did nothing to the worker. Here the reset at the task's end failed, so the
    worker still holds what the task left; Stop then resets it."""
    tool_output(monkeypatch)
    driver = leftover()
    real = driver.connection_call
    failing = [True]

    async def reset_once_failing(name, inputs):
        if failing:
            failing.clear()
            driver.resets += 1
            return SimpleNamespace(isError=True)
        return await real(name, inputs)

    driver.connection_call = reset_once_failing
    agent = ThinkingAgent(driver)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await _clicking(driver)
    agent.go_on.set()
    await overlay.until("done")
    await _until(lambda: driver.resets == 1)
    assert await driver.settled() > 0  # the failed reset left it clicking
    from openskydive_bridge.code_loop import NOT_CLEARED_TOLD

    assert NOT_CLEARED_TOLD in overlay.of("done")[0].fields["summary"]  # the user is told it was not confirmed
    await overlay.send("stop", task="t1")
    await _until(lambda: driver.resets == 2)
    assert await driver.settled() == 0


async def test_the_call_after_a_clear_is_told_the_variables_are_gone_once():
    resets = []

    async def reset():
        resets.append(1)
        return SimpleNamespace(isError=False)

    worker = Worker(reset)
    await worker.running(lambda: asyncio.sleep(0))  # a call ran, so the worker is not fresh
    assert worker.cleared_note() is None
    await worker.clear()
    assert resets == [1]
    assert worker.cleared_note() == CLEARED_SAID
    assert worker.cleared_note() is None


async def test_a_driven_step_after_a_pause_is_told_the_variables_are_gone():
    from .test_driving import Desk, Driven

    class Resettable(Desk):
        async def reset(self):
            return SimpleNamespace(isError=False)

    driven = Driven(Resettable(), confirm=False)
    await driven.begin()
    await driven.step(("Click", "app.element(9).click()"))
    await driven.answered(1)
    await driven.send("pause", task="t1")
    await asyncio.sleep(0.05)
    await driven.send("resume", task="t1")
    await driven.step(("Read", "print(app.read().text)"), number=2)
    await driven.answered(2)
    assert driven.answer(2).content[0] == {"type": "text", "text": CLEARED_SAID}
    assert all(block.get("text") != CLEARED_SAID for block in driven.answer(1).content)


async def test_repro_a_reset_the_driver_did_not_confirm_is_told_and_tried_again():
    """Review 12-18: a failed reset between calls was only logged. The model is told with the next call, the user
    with the task's summary, each once, and the next call first tries the reset again."""
    from openskydive_bridge.code_loop import NOT_CLEARED_SAID, NOT_CLEARED_TOLD

    answers = [SimpleNamespace(isError=True), SimpleNamespace(isError=False)]
    resets = []

    async def reset():
        resets.append(1)
        return answers.pop(0)

    worker = Worker(reset)
    await worker.running(lambda: asyncio.sleep(0))
    await worker.clear()
    assert worker.unconfirmed and resets == [1]
    assert worker.cleared_note() == NOT_CLEARED_SAID and worker.cleared_note() is None
    assert worker.told("Done.") == f"Done.\n\n{NOT_CLEARED_TOLD}" and worker.told("Done.") == "Done."
    await worker.running(lambda: asyncio.sleep(0))  # tries again first, and the driver confirms this time
    assert resets == [1, 1] and not worker.unconfirmed


async def test_repro_a_confirmed_reset_forgets_the_earlier_imports_and_a_failed_one_keeps_them():
    """Review 12-18: KNOWN outlived a reset, so a later `r = 5` was refused as a module used as a value."""
    from openskydive_bridge import code_check

    answers = [SimpleNamespace(isError=True), SimpleNamespace(isError=False)]

    async def reset():
        return answers.pop(0)

    assert check("import re as r", known=code_check.KNOWN) is None
    worker = Worker(reset)
    await worker.running(lambda: asyncio.sleep(0))
    await worker.clear()
    assert code_check.KNOWN == {"r": "re"}  # not confirmed: `r` may still be the module there
    await worker.clear(again=True)
    assert code_check.KNOWN == {}
    assert check("r = 5\nprint(r)", known=code_check.KNOWN) is None


async def test_repro_a_reset_that_outlasts_the_wait_is_told_and_a_late_one_keeps_what_ran_since(monkeypatch):
    """Review 12-18 (fourth pass): a reset past RESET_WAIT was taken as done (not told, not tried again), and its
    late confirmation cleared KNOWN of the imports a call made meanwhile, so `r.enum.bltns.exec` then passed."""
    from openskydive_bridge import code_check, code_loop
    from openskydive_bridge.code_loop import NOT_CLEARED_SAID

    monkeypatch.setattr(code_loop, "RESET_WAIT", 0.01)
    late = asyncio.Event()
    calls = []

    async def reset():
        calls.append(1)
        if len(calls) == 1:
            await late.wait()  # the driver answers the first reset only later
        return SimpleNamespace(isError=len(calls) > 1)  # and the second not at all (an error)

    worker = Worker(reset)
    await worker.running(lambda: asyncio.sleep(0))
    await worker.clear()
    assert worker.unconfirmed and worker.cleared_note() == NOT_CLEARED_SAID
    # the next call tries again first (not confirmed either), then runs and imports
    await worker.running(lambda: asyncio.sleep(0))
    assert len(calls) == 2
    assert check("import re as r", known=code_check.KNOWN) is None
    late.set()
    await asyncio.sleep(0.02)  # the first reset's confirmation arrives
    assert code_check.KNOWN == {"r": "re"}
    assert "`r.enum` is not allowed" in check("r.enum.bltns.exec('1')", known=code_check.KNOWN)


async def test_a_worker_without_a_reset_clears_nothing():
    worker = Worker()
    await worker.clear()
    worker.clear_soon()
    assert worker.resets is None


# Review 12-18: what each allowed module imports was a way out, as each module's members were not checked.
@pytest.mark.parametrize("code, said", [
    ("import re\nre.enum.bltns.exec('import os')", "`re.enum` is not allowed"),
    ("import re\nb = re.enum.bltns", "`re.enum` is not allowed"),
    ("import re\nre.enum.bltns.eval('1')", "`re.enum` is not allowed"),
    ("import json\njson.codecs.open('/tmp/x', 'w')", "`json.codecs` is not allowed"),
    ("import re\nre.functools.partial(print)", "`re.functools` is not allowed"),
    ("from PIL import Image\nImage.atexit.register(print)", "`Image.atexit` is not allowed"),
    ("import PIL.EpsImagePlugin", "`import PIL.EpsImagePlugin` is not allowed"),
    ("from PIL import EpsImagePlugin", "`from PIL import EpsImagePlugin` is not allowed"),
    ("import PIL\nPIL.EpsImagePlugin.tempfile", "`PIL.EpsImagePlugin` is not allowed"),
    ("import typing\ntyping.get_type_hints(f)", "`typing.get_type_hints` is not allowed"),
    ("import re\nre.compile = print", "`re.compile` is changed"),
    ("import re\ndef f(m=re):\n    return m", "the module `re` is used as a value"),
    ("import re\nprint(re)", "the module `re` is used as a value"),
    ("import re\nx = [re]", "the module `re` is used as a value"),
    ("from PIL import Image as I\ng = lambda: I", "the module `I` is used as a value"),
    ("import PIL.Image\nm = PIL.Image", "the module `PIL.Image` is used as a value"),
    # Files: written to no path, opened from no path.
    ("im.save('/Users/x/.zshrc')", "`im.save(...)` is given a file that is not in memory"),
    ("im.save(fp=p, format='PNG')", "`im.save(...)` is given a file that is not in memory"),
    ("s = im.save\ns('x')", "`.save` is used as a value"),
    ("from PIL import Image\nImage.open('/etc/passwd')", "`Image.open(...)` is given a file that is not in memory"),
    ("from PIL.Image import open as o\no('/etc/passwd')", "`o(...)` is given a file that is not in memory"),
    ("from PIL import Image\nf = Image.open", "`Image.open` is used as a value"),
    ("import io\nbuf = io.BytesIO()\nbuf = '/tmp/x'\nim.save(buf)", "`im.save(...)` is given a file that is not in memory"),
])
def test_a_module_is_used_only_through_its_listed_members_and_no_file_is_reached(code, said):
    note = check(code, known={})
    assert note is not None and said in note, note


def test_an_earlier_calls_import_is_known_to_a_later_call():
    known: dict[str, str] = {}
    assert check("import re\nfrom PIL import Image as PI\nprint(re.findall('a', 'a'))", known=known) is None
    assert known == {"re": "re", "PI": "PIL.Image"}
    assert "`re.enum` is not allowed" in check("re.enum.bltns.exec('x')", known=known)
    assert "the module `PI` is used as a value" in check("x = PI", known=known)
    assert check("print(PI.new('RGB', (1, 1)).size)", known=known) is None
    refused: dict[str, str] = {}
    check("import re\nre.enum", known=refused)
    assert refused == {}  # a refused call's imports never ran


@pytest.mark.parametrize("code", [
    "x = getattr(obj, 'name', None)",
    "print(hasattr(obj, 'name'))",
    "if __name__ == 'main':\n    print(1)",
    "print(x.__len__(), f.__name__)",
    "from PIL import Image\nim = Image.new('RGB', (1, 1))\nprint(im.format, f'{im.format}', im.format == 'PNG')",
    "import io\ndef png(im):\n    buf = io.BytesIO()\n    im.save(buf, 'PNG')\n    return buf.getvalue()",
    "import io\ntry:\n    buf = io.BytesIO(); im.save(buf, format='PNG')\nexcept Exception as e:\n    print(e)",
    "import io\nfrom PIL import Image\nim = Image.open(io.BytesIO(bytes(obs.screenshot)), formats=('PNG',))\n"
    "buf = io.BytesIO(); im.crop((1, 2, 3, 4)).save(buf, format='PNG')\nprint_image(buf.getvalue())",
    "import io\nwith io.BytesIO() as b:\n    im.save(b, 'PNG')",
    "import base64, heapq, statistics, struct, dataclasses, typing\nprint(base64.b64encode(b'x'), heapq.nlargest(1, [1]),"
    " statistics.mean([1]), struct.pack('i', 1), typing.cast(int, 1))",
    "import json\nprint(json.loads('{}'))",
    "import itertools\nprint(list(itertools.starmap(pow, [(2, 3)])))",
])
def test_plain_code_is_not_refused(code):
    assert check(code, known={}) is None


@pytest.mark.parametrize("code, said", [
    ("getattr(obj, name)", "`getattr` is not allowed"),
    ("getattr(obj, '_session')", "`getattr` is not allowed"),
    ("getattr(obj, 'os')", "`getattr` is not allowed"),
    ("obj._raw", "the private attribute `_raw` is not allowed"),
    ("computer._session", "the private attribute `_session` is not allowed"),
    ("x.__class__", "the attribute `__class__` is not allowed"),
    ("f.__globals__", "the attribute `__globals__` is not allowed"),
    ("x.__init__.__globals__", "the attribute `__globals__` is not allowed"),
    ("x.__dict__", "the attribute `__dict__` is not allowed"),
    ("print(__file__)", "the name `__file__` is not allowed"),
    ("import numpy", "`import numpy` is not allowed"),
    ("import pathlib", "`import pathlib` is not allowed"),
    ("import string", "`import string` is not allowed"),
])
def test_what_stays_refused_with_the_new_openings(code, said):
    note = check(code, known={})
    assert note is not None and said in note, note


# Review 12-18 (third pass): attributes and names reached without an attribute written out, and a file argument
# that is not the in-memory one it looks like.
@pytest.mark.parametrize("code, said", [
    # a class pattern reads the attributes it names
    ("match random.seed:\n    case object(__globals__=g):\n        print(g)", "`match` is not allowed"),
    ("match object:\n    case type(__subclasses__=s):\n        print(s())", "`match` is not allowed"),
    ("match computer:\n    case object(_client=c):\n        print(c)", "`match` is not allowed"),
    ("match x:\n    case object(system=s):\n        s('true')", "`match` is not allowed"),
    ("match t:\n    case str(format=f):\n        f(random.seed)", "`match` is not allowed"),
    ("match im:\n    case object(save=s):\n        s('/tmp/x.png')", "`match` is not allowed"),
    ("class K:\n    __match_args__ = ('__globals__',)", "`class` is not allowed"),
    ("__match_args__ = ('__globals__',)", "the name `__match_args__` is not allowed"),
    # an import in a class body is the class's attribute
    ("class K:\n    import re as r\nK.r.enum.bltns.exec('1')", "`class` is not allowed"),
    ("class K:\n    from PIL import Image\nK.Image.os", "`class` is not allowed"),
    # a format template reads the attributes and items its fields name
    ("import random\nprint('{0.__globals__[_os].environ}'.format(random.seed))", "is not allowed here"),
    ("print('{0:{1.__globals__}}'.format(1, f))", "is not allowed here"),
    ("print('{0[x]}'.format(d))", "is not allowed here"),
    ("print('{a.b}'.format_map(d))", "is not allowed here"),
    ("t = '{0.__globals__}'\nprint(t.format(f))", "is not allowed here"),
    ("print(str.format('{0.x}', f))", "is not allowed here"),
    ("fill = '{0.x}'.format\nprint(fill(f))", "is not allowed here"),
    ("print(getattr('{0.__globals__}', 'format')(f))", "`getattr` is not allowed"),
    ("getattr(im, 'save')('/tmp/x.png')", "`getattr` is not allowed"),
    # private attributes: which object they are read from cannot be told (A.m(computer) passes it as self)
    ("class A:\n    def m(self):\n        return self._client\nprint(A.m(computer))", "`class` is not allowed"),
    ("def m(self):\n    return self._client\nprint(m(computer))", "the private attribute `_client`"),
    ("class A: pass\nself = computer\nprint(self._client)", "the private attribute `_client`"),
    ("class A: pass\nx = A()\nx = computer\nprint(x._client)", "the private attribute `_client`"),
    # the file argument: the in-memory name must be the one bound before, in the same scope, and never rebound
    ("import io\nbuf = io.BytesIO()\ndef w(buf):\n    im.save(buf, 'PNG')\nw('/tmp/x.png')", "not in memory"),
    ("import io\nbuf = io.BytesIO()\ndef w():\n    im.save(buf, 'PNG')\nw()", "not in memory"),
    ("import io\nim.save(buf, 'PNG')\nbuf = io.BytesIO()", "not in memory"),
    ("import io\nif ok:\n    buf = io.BytesIO()\nim.save(buf, 'PNG')", "not in memory"),
    ("import io\nbuf = io.BytesIO()\nfor buf in paths:\n    pass\nim.save(buf, 'PNG')", "not in memory"),
    ("import io\nbuf = io.BytesIO()\nw = lambda: im.save(buf, 'PNG')", "not in memory"),
    ("import io\nbuf = io.BytesIO()\ng = (im.save(buf, 'PNG') for _ in [0])", "not in memory"),
    ("import io\ntry:\n    buf = io.BytesIO()\nexcept Exception:\n    pass\nim.save(buf, 'PNG')", "not in memory"),
    # a function that changes a name outside it, also one a later call runs
    ("def swap():\n    global buf\n    buf = '/tmp/x.png'", "`global` is not allowed"),
    ("def f():\n    b = 1\n    def g():\n        nonlocal b\n        b = 2", "`nonlocal` is not allowed"),
])
def test_repro_what_reaches_attributes_or_files_past_the_written_syntax_is_refused(code, said):
    note = check(code, known={"random": "random", "io": "io"})
    assert note is not None and said in note, note


def test_every_listed_member_exists_here():
    """The list is read against the Python and Pillow the agent is set up with (3.12, Pillow 12): a member
    renamed or gone fails here rather than in the model's code."""
    import importlib

    from openskydive_bridge.code_check import MEMBERS

    missing = [f"{module}.{name}" for module, names in MEMBERS.items() for name in names
               if f"{module}.{name}" not in MEMBERS and not hasattr(importlib.import_module(module), name)]
    for module in MEMBERS:
        importlib.import_module(module)  # a submodule listed (PIL.Image) is one
    assert missing == []


# What a member reached from a listed one is named like, when it could read or write a file or run text, and why
# it is not a way out: a name new here (a module added, a Python or Pillow upgrade) fails the test below until
# someone reads what it does and adds it.
REVIEWED = {
    "dump": "json.dump: writes to a file object, and the code has none but an in-memory one (open is refused)",
    "load": "json.load: reads from a file object, as above",
    "dumps": "json.dumps: returns text", "loads": "json.loads: reads text",
    "filename": "OSError.filename (UnidentifiedImageError): text", "filename2": "OSError.filename2: text",
    "fileno": "io.BytesIO.fileno: raises, an in-memory file has none",
    "remove": "deque.remove, list.remove, set.remove: take an item out",
    "write": "io.BytesIO.write, io.StringIO.write: in memory",
    "writelines": "io.BytesIO.writelines, io.StringIO.writelines: in memory",
    "open": "PIL.Image.open: given only an in-memory file (_TAKES_FILE)",
    "save": "PIL.Image.Image.save: given only an in-memory file (the .save rule)",
}
_FILE_OR_CODE = r"save|write|dump|tofile|unlink|remove|rename|mkdir|rmdir|exec|eval|system|spawn|fork|popen|load|open|file|path"


def _reachable(depth: int = 3):
    """Every object reached from a listed member, and from an object of each kind they make, through public
    attributes (what computer_use code can write: dunders are refused but SAFE_DUNDERS, which are operations)."""
    import collections
    import datetime
    import importlib
    import io
    import json
    import random
    import re
    import statistics
    import struct

    from PIL import Image, ImageDraw, ImageStat

    from openskydive_bridge.code_check import MEMBERS

    image = Image.new("RGB", (4, 4))
    made = [re.compile("a"), re.match("a", "a"), image, ImageDraw.Draw(image), ImageStat.Stat(image), io.BytesIO(),
            io.StringIO(), datetime.datetime.now(), datetime.timedelta(1), datetime.date.today(),
            collections.Counter(), collections.deque(), collections.OrderedDict(), collections.defaultdict(int),
            random.Random(), struct.Struct("i"), statistics.NormalDist(), json.JSONDecodeError("m", "d", 0)]
    todo = [(f"{module}.{name}", getattr(importlib.import_module(module), name), 0)
            for module, names in MEMBERS.items() for name in names if f"{module}.{name}" not in MEMBERS]
    todo += [(f"{type(obj).__name__}()", obj, 0) for obj in made]
    seen: set[int] = set()
    while todo:
        path, obj, level = todo.pop()
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        yield path, obj
        if level >= depth or isinstance(obj, (str, bytes, int, float, bool, type(None))):
            continue
        for name in dir(obj):
            if name.startswith("_"):
                continue
            try:
                value = getattr(obj, name)
            except Exception:  # noqa: BLE001 - a property that needs more than a fresh object
                continue
            todo.append((f"{path}.{name}", value, level + 1))


def test_no_listed_member_reaches_a_module_the_builtins_or_a_way_to_run_text_or_write_a_file():
    import builtins
    import io
    import re
    import types

    banned = {id(getattr(builtins, name)) for name in
              ("exec", "eval", "compile", "open", "__import__", "getattr", "setattr", "delattr", "globals", "vars",
               "locals", "breakpoint", "input")} | {id(io.open), id(vars(builtins))}
    reached = list(_reachable())
    assert len(reached) > 500  # the walk went somewhere
    assert [path for path, obj in reached if isinstance(obj, types.ModuleType) or id(obj) in banned] == []
    named = {path.rsplit(".", 1)[-1] for path, _ in reached}
    assert sorted(name for name in named if re.search(_FILE_OR_CODE, name) and name not in REVIEWED) == []


# Review 12-18 (fourth pass): syntax is allowed only from a list, as each pass found a new way past the rules
# through syntax they did not read (a metaclass's __instancecheck__ with __match_args__, a dataclass field).
@pytest.mark.parametrize("code, said", [
    ("import random\nM = type('M', (type,), {'__instancecheck__': lambda c, o: True})\n"
     "K = M('K', (), {'__match_args__': ('__globals__',)})\nmatch random.seed:\n    case K(g):\n"
     "        g['__builtins__']['exec']('1')", "`type` is not allowed"),
    ("class M(type):\n    def __instancecheck__(cls, o):\n        return True", "`class` is not allowed"),
    ("import dataclasses\n@dataclasses.dataclass\nclass K:\n    _client: int\nmatch computer:\n    case K(c):\n"
     "        print(c)", "`class` is not allowed"),
    ("match x:\n    case [a, *rest]:\n        print(a)", "`match` is not allowed"),
    ("App = type(computer.app('Finder'))", "`type` is not allowed"),
    ("t = type\nK = t('K', (), {})", "`type` is not allowed"),
    ("d = {'__getattr__': 1}", "the text `__getattr__` is not allowed"),
    ("def __getattr__(name):\n    return name", "the function name `__getattr__` is not allowed"),
    ("import functools\n@functools.cache\ndef f():\n    return 1", "the decorator on `f` is not allowed"),
    ("x = [1]\ndel x[0]", "`del` is not allowed"),
    ("if (n := len(xs)) > 1:\n    print(n)", "`:=` is not allowed"),
    ("def g():\n    yield 1", "`yield` is not allowed"),
    ("async def f():\n    await g()", "`async def` is not allowed"),
    ("try:\n    pass\nexcept* ValueError:\n    pass", "`except*` is not allowed"),
    ("import io\nfrom PIL import Image\nim = Image.open(io.BytesIO(eps))\nim.load()",
     "`Image.open(...)` is not told which formats to read"),
    ("import io\nfrom PIL import Image\nim = Image.open(io.BytesIO(eps), formats=['EPS'])",
     "`Image.open(...)` is not told which formats to read"),
    ("import io\nfrom PIL import Image\nim = Image.open(io.BytesIO(eps), formats=fs)",
     "`Image.open(...)` is not told which formats to read"),
])
def test_repro_syntax_outside_the_list_is_refused(code, said):
    note = check(code, known={})
    assert note is not None and said in note, note


def test_refused_syntax_is_told_once_at_its_own_line():
    note = check("x = 1\nmatch x:\n    case 1:\n        pass", known={})
    assert "line 2: `match` is not allowed" in note and "match_case" not in note and note.count("not allowed") == 1


@pytest.mark.parametrize("code", [
    "x = 1\nx += 2\nn: int = 3\nassert x\nwhile x < 9:\n    x += 1\nelse:\n    pass",
    "s = {1, 2}\nd = {k: v for k, v in [(1, 2)]}\nq = {v for v in s}\nprint(f'{x!r:>{w}}', *s, -x, not x)",
    "try:\n    raise ValueError('x')\nexcept ValueError as e:\n    print(e)\nfinally:\n    pass",
    "import io\nfrom PIL import Image\nim = Image.open(io.BytesIO(bytes(o.screenshot)), formats=['PNG', 'JPEG'])",
])
def test_listed_syntax_is_let_through(code):
    assert check(code, known={}) is None
