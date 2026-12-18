"""computer_use code that keeps clicking with nobody checking each click (code_loop.py).

The repro at the end needs no model: a stand-in agent sends one computer_use call, as RealAgent does, through
the real Session, Authorizer and Arbiter, to a stand-in driver that runs the code's loop, one click every few ms,
until the code ends or the call is cancelled.
"""

import asyncio
from types import SimpleNamespace

import pytest

from openskydive_bridge import code_loop
from openskydive_bridge.arbiter import Arbiter, pause_button, resume_button, stop
from openskydive_bridge.code_loop import PAUSED_NOTE, Cut, limited, loop_note, watches_and_clicks
from openskydive_bridge.openjiuwen_shapes import Call
from openskydive_bridge.real_agent import RealAgent, screen

from .test_session import Overlay

# The shape the default agent wrote on the desktop (12-18): read the window, find blue pixels, click them.
BLUE_BOX = """import time
from PIL import Image
app = computer.app("Google Chrome")
end = time.time() + 75
while time.time() < end:
    shot = app.read(view="image")
    img = Image.open(shot.images[0])
    for x, y in [(i, j) for i in range(0, img.width, 8) for j in range(0, img.height, 8)]:
        if img.getpixel((x, y))[:3] == (0, 0, 255):
            app.click(at=(x, y))
            break
"""
# The same clicking with no read in it: not found by the check before; the limit and a pause stop it.
BLIND = """import time
app = computer.app("Google Chrome")
while True:
    app.click(at=(40, 40))
    time.sleep(0.01)
"""


# --- The check before a call is asked about ---------------------------------------------------------------

@pytest.mark.parametrize("code", [
    BLUE_BOX,
    "for i in range(9):\n    app.click(at=(10, 10 + i))\n    print(app.read().text)",
    "while 'Done' not in app.read(view='tree').text:\n    app.element(4).click()",
    "[app.click(at=p) for p in points if app.read().text]",
    "async def go():\n    async for f in frames():\n        app.double_click(at=f.spot(computer.screenshot()))",
    "import PIL.ImageGrab as ImageGrab\nfor _ in range(5):\n    ImageGrab.grab(); app.element(2).perform_action('AXPress')",
    # Desktop runs: the one call of 1159 the check finds, probing by clicking global points and reading after each.
    "for pt in [(116,341),(116,378)]:\n    computer.click(at=pt)\n    s = a.read(window=39, full=True).text",
])
def test_a_loop_that_reads_the_screen_and_clicks_is_found(code):
    assert watches_and_clicks(code)


@pytest.mark.parametrize("code", [
    "for k in '12*7=':\n    app.press_key(k)",  # keys one by one
    "for _ in range(6):\n    app.scroll(down=3)\n    print(app.read().text)",  # scroll and read
    "import time\nfor _ in range(20):\n    time.sleep(3)\n    if 'Done' in app.read().text:\n        break",  # polling
    "for x in xs:\n    app.click(at=(x, 9))",  # clicks, no read: left to the limit
    "shot = app.read()\napp.click(at=(1, 2))",  # read and click, no loop
    "for p in blue(app.read(view='image')):\n    app.click(at=p)",  # one read before the loop, not in it
    "app.type_text('while True: app.click(); app.read()')",  # words in a string
    "# for each: app.read(); app.click()\napp.read()",  # a comment
    "while (",  # does not parse: the driver says so
])
def test_other_loops_and_code_are_not_found(code):
    assert not watches_and_clicks(code)


def test_the_note_points_to_watch_and_click_only_where_it_is_offered():
    assert "watch_and_click" in loop_note(BLUE_BOX, offers_watch=True)
    offered_not = loop_note(BLUE_BOX, offers_watch=False)
    assert offered_not.startswith("Not run:") and "watch_and_click" not in offered_not and "one step" in offered_not
    assert loop_note("app.read()", offers_watch=True) is None


async def test_screen_refuses_the_loop_without_asking_and_lets_other_code_be_asked_about():
    asked = []

    async def authorize(title, code):
        asked.append(title)
        return None

    note = await screen({"title": "Click the blue box", "code": BLUE_BOX}, authorize)
    assert note == loop_note(BLUE_BOX, offers_watch=False) and asked == []
    assert "watch_and_click" in await screen({"title": "Again", "code": BLUE_BOX}, authorize, True)
    call = await screen({"title": "Keys", "code": "for k in '12':\n    app.press_key(k)"}, authorize)
    assert isinstance(call, Call) and asked == ["Keys"]


async def test_the_check_comes_before_every_existing_check():
    """It only refuses more: a call the Authorizer refuses is still refused, with the Authorizer's note."""
    async def refuses(title, code):
        return "Not run: the user chose Skip."

    assert await screen({"title": "Read", "code": "app.read()"}, refuses) == "Not run: the user chose Skip."


# --- The limit and the pause ------------------------------------------------------------------------------

class Calls:
    """A driver call that takes ``seconds`` and says whether it was cancelled."""

    def __init__(self, seconds):
        self.seconds, self.cancelled, self.ended = seconds, False, False

    async def __call__(self):
        try:
            await asyncio.sleep(self.seconds)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        self.ended = True
        return "result"


async def test_a_call_that_sends_input_is_cancelled_at_the_limit():
    call = Calls(5)
    out = await limited(call, BLIND, None, limit=0.05)
    assert isinstance(out, Cut) and call.cancelled and out.note.startswith("Stopped after")
    assert "watch_and_click" not in out.note
    assert "watch_and_click" in (await limited(Calls(5), BLIND, None, limit=0.05, offers_watch=True)).note


async def test_the_limit_is_fifteen_seconds_by_default(monkeypatch):
    assert code_loop.INPUT_CALL_LIMIT == 15.0
    assert code_loop.limit_note(False).startswith("Stopped after 15 s")
    monkeypatch.setattr(code_loop, "INPUT_CALL_LIMIT", 0.05)
    assert isinstance(await limited(Calls(5), BLIND, None), Cut)


async def test_a_call_that_only_reads_is_not_limited():
    call = Calls(0.2)
    assert await limited(call, "import time\ntime.sleep(30)\nprint(app.read().text)", None, limit=0.05) == "result"
    assert call.ended and not call.cancelled


async def test_a_call_that_ends_in_time_gives_its_own_result():
    assert await limited(Calls(0.01), BLIND, None, limit=1) == "result"


async def test_a_pause_cancels_a_call_that_sends_input_and_a_resume_does_not_bring_it_back():
    arbiter = Arbiter()
    call = Calls(5)
    running = asyncio.ensure_future(limited(call, BLIND, arbiter.held, limit=10))
    await asyncio.sleep(0.02)
    assert arbiter.signal(pause_button("Paused"))
    out = await asyncio.wait_for(running, 1)
    assert isinstance(out, Cut) and out.note == PAUSED_NOTE and call.cancelled
    arbiter.signal(resume_button())
    # Unpaused again: the next call runs as any other.
    assert await limited(Calls(0.01), BLIND, arbiter.held, limit=10) == "result"


async def test_a_pause_does_not_cancel_a_call_that_only_reads():
    arbiter = Arbiter()
    call = Calls(0.1)
    running = asyncio.ensure_future(limited(call, "app.read()", arbiter.held, limit=10))
    await asyncio.sleep(0.02)
    arbiter.signal(pause_button("Paused"))
    assert await running == "result" and not call.cancelled


async def test_a_stop_cancels_the_call_as_before():
    call = Calls(5)
    running = asyncio.ensure_future(limited(call, BLIND, Arbiter().held, limit=10))
    await asyncio.sleep(0.02)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert call.cancelled


async def test_a_held_run_s_stop_signal_also_cuts_the_call():
    arbiter = Arbiter()
    running = asyncio.ensure_future(limited(Calls(5), BLIND, arbiter.held, limit=10))
    await asyncio.sleep(0.02)
    arbiter.signal(stop())
    assert isinstance(await asyncio.wait_for(running, 1), Cut)


async def test_a_call_that_fails_on_its_own_fails_as_before():
    async def broken():
        raise RuntimeError("transport")

    with pytest.raises(RuntimeError):
        await limited(broken, BLIND, None, limit=1)


# --- Repro: a click loop through the real Session, no model -----------------------------------------------

class LoopingDriver:
    """Stands for the driver running the model's code: each turn of its loop is one click, every 5 ms, until the
    code's own end (``seconds``) or the call is cancelled. It reports the call as the toolkit does."""

    def __init__(self, seconds):
        self.seconds, self.clicks, self.cancelled, self.on_event = seconds, 0, False, None

    async def call(self, name, inputs):
        self.on_event("tool_call", {"name": name, "arguments": inputs})
        end = asyncio.get_running_loop().time() + self.seconds
        try:
            while asyncio.get_running_loop().time() < end:
                self.clicks += 1
                await asyncio.sleep(0.005)
        except asyncio.CancelledError:
            self.cancelled = True
            self.on_event("tool_cancelled", {"name": name, "effect": "possible"})
            raise
        self.on_event("tool_result", {"name": name, "result": {"content": [], "isError": False}})
        return SimpleNamespace(success=True, data={"content": f"{self.clicks} clicks"}, error=None)


def tool_output(monkeypatch):
    """openJiuwen's ToolOutput, loaded before the run as a built agent has it; a stand-in of the same shape where
    the agent is not installed (CI installs the bridge alone), taken away after the test."""
    import sys
    import types

    try:
        import openjiuwen.core.foundation.tool.schema  # noqa: F401
    except ModuleNotFoundError:
        names = ["openjiuwen", "openjiuwen.core", "openjiuwen.core.foundation", "openjiuwen.core.foundation.tool",
                 "openjiuwen.core.foundation.tool.schema"]
        for name in names:
            monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
        sys.modules[names[-1]].ToolOutput = lambda **fields: SimpleNamespace(**fields)


class LoopAgent(RealAgent):
    """RealAgent's own computer_use path (screen, then the toolkit's call) for one call of ``code``."""

    def __init__(self, driver, code):
        super().__init__({})
        self.driver, self.code, self.told = driver, code, None
        self.toolkit = SimpleNamespace(call=driver.call, connection=SimpleNamespace(call=driver.call))
        self._refresh_apps(self.toolkit)

    async def run(self, query, conversation_id, on_event, authorize):
        self._on_event, self._authorize, self.driver.on_event = on_event, authorize, on_event
        outcome = await screen({"title": "Click the blue box", "code": self.code}, authorize)
        if not isinstance(outcome, Call):
            self.told = outcome
            return outcome
        out = await self.toolkit.call("computer_use", outcome.arguments)
        self.told = out.error or out.data["content"]
        return self.told


async def test_repro_the_blue_box_loop_is_not_run():
    """Before: the loop ran its whole length, every click unchecked. Now it is refused before it is asked about."""
    driver = LoopingDriver(1.0)
    agent = LoopAgent(driver, BLUE_BOX)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await overlay.until("done")
    assert driver.clicks == 0 and agent.told.startswith("Not run: this code clicks inside a loop")


async def test_repro_pause_cancels_a_click_loop_while_it_runs(monkeypatch):
    """Before: Pause only held the next step, and the loop went on clicking to its end. Now the call is cancelled."""
    tool_output(monkeypatch)
    driver = LoopingDriver(2.0)
    agent = LoopAgent(driver, BLIND)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    async with asyncio.timeout(1):
        while driver.clicks < 10:
            await asyncio.sleep(0.005)
    await overlay.send("pause", task="t1")
    at_pause = driver.clicks
    await overlay.until("done")
    assert driver.cancelled and driver.clicks - at_pause <= 2 and agent.told == PAUSED_NOTE


async def test_repro_a_click_loop_with_no_read_is_cancelled_at_the_limit(monkeypatch):
    """Before: nothing limited a call that kept sending input. Now it is cancelled at the limit (15 s; 0.1 s here)."""
    tool_output(monkeypatch)
    monkeypatch.setattr(code_loop, "INPUT_CALL_LIMIT", 0.1)
    driver = LoopingDriver(2.0)
    agent = LoopAgent(driver, BLIND)
    overlay = Overlay(agent, confirm=False)
    await overlay.start()
    await overlay.until("done")
    assert driver.cancelled and agent.told.startswith("Stopped after 0.1 s")


# --- Steps another agent drives go the same way -----------------------------------------------------------

async def test_a_driven_step_with_a_click_loop_is_not_run():
    from .test_driving import Driven

    driven = Driven(confirm=False)
    await driven.begin()
    await driven.step(("Click the blue box", BLUE_BOX))
    answer = await driven.answered(1)
    assert answer.outcome == "not_run" and answer.note == loop_note(BLUE_BOX, offers_watch=False)
    assert driven.desk.calls == []


async def test_a_driven_step_that_sends_input_is_cut_at_the_limit_and_by_a_pause(monkeypatch):
    from .test_driving import Desk, Driven

    monkeypatch.setattr(code_loop, "INPUT_CALL_LIMIT", 0.05)
    driven = Driven(Desk(slow=5), confirm=False)
    await driven.begin()
    await driven.step(("Click", BLIND))
    answer = await driven.answered(1)
    assert answer.outcome == "ran" and answer.is_error and answer.content[0]["text"].startswith("Stopped after")

    monkeypatch.setattr(code_loop, "INPUT_CALL_LIMIT", 10)
    await driven.step(("Click", BLIND), number=2)
    await driven.until(lambda: len(driven.desk.calls) == 2)
    await driven.send("pause", task="t1")
    answer = await driven.answered(2)
    assert answer.is_error and answer.content[0]["text"] == PAUSED_NOTE
