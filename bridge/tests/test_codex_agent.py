"""Codex CLI as the agent's model: its steps go through the same checks as every other step.

Codex itself is a stand-in (codex_app_server_stand_in.py): the same JSON-RPC lines, no model, no network.
"""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from openskydive_bridge import codex_cli, doctor
from openskydive_bridge.codex_agent import CodexAgent, chosen, content_items, step_of, turn_failure
from openskydive_bridge.driver import Driving
from openskydive_bridge.failure import reason_for
from openskydive_bridge.openjiuwen_shapes import AgentFailed
from openskydive_bridge.protocol import StepAnswer
from openskydive_bridge.redact import Redactor
from openskydive_bridge.scope import EveryApp
from openskydive_bridge.session import Session

from .test_driving import Desk, command

STAND_IN = Path(__file__).with_name("codex_app_server_stand_in.py")
READ_NOTEPAD = {"tool": "observe", "arguments": {"app": "Notepad"}}
TYPE_HELLO = {"tool": "act", "arguments": {"title": "Type Hello World",
                                           "code": "computer.app('Notepad').element(2).type_text('Hello World')"}}
SEND = {"tool": "act", "arguments": {"title": "Send the reply", "code": "computer.app('Mail').element(5).click()"}}


async def _spawn_stand_in(exe, *args, **options):
    options.pop("creationflags", None)
    return await asyncio.create_subprocess_exec(sys.executable, str(STAND_IN), *args, **options)


def start_stand_in(env):
    return codex_cli.start_server(env, spawn=_spawn_stand_in, find=lambda _: Path("codex"))


@pytest.fixture
def stand_in(monkeypatch, tmp_path):
    """Sets what the stand-in does; returns a reader of what it received."""
    log = tmp_path / "received.jsonl"
    monkeypatch.setenv("STAND_IN_LOG", str(log))

    class StandIn:
        def script(self, *steps):
            monkeypatch.setenv("STAND_IN_SCRIPT", json.dumps(list(steps)))

        def set(self, name, value):
            monkeypatch.setenv(name, value)

        def received(self, method=None):
            if not log.exists():
                return []
            messages = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            return [m for m in messages if method is None or m.get("method") == method]

    stand = StandIn()
    stand.script()
    return stand


class Overlay:
    """Stands where the app does: a session with a Codex agent, collecting its events."""

    def __init__(self, desk=None, env=None):
        self.desk = desk or Desk()
        self.events = []
        self.agent = CodexAgent(env or {"OPENSKYDIVE_PROVIDER": "codex"}, self.desk, start=start_stand_in)
        self.session = Session(self.agent, self.events.append, scope=EveryApp(), keys_timeout=1.0,
                               driving=Driving(self.desk, lambda answer: None))

    async def send(self, kind, **fields):
        await self.session.handle(command(kind, **fields))

    async def start(self, text="Type Hello World in Notepad"):
        await self.send("start", task="t1", text=text, mode="act")

    def of(self, kind):
        return [e for e in self.events if e.type == kind]

    async def until(self, check, seconds=10):
        async with asyncio.timeout(seconds):
            while not check():
                await asyncio.sleep(0.01)

    async def ended(self):
        await self.until(lambda: self.of("done") or self.of("failed") or self.of("stopped"))

    async def close(self):
        await self.session.close()
        await self.agent.close()


# ---- the parts ----


def test_codex_is_chosen_by_the_provider_setting():
    assert chosen({"OPENSKYDIVE_PROVIDER": "codex"}) and chosen({"OPENSKYDIVE_PROVIDER": " Codex "})
    assert not chosen({"OPENSKYDIVE_PROVIDER": "openrouter"}) and not chosen({})


def test_observe_reads_a_window_and_act_runs_its_code():
    assert step_of("observe", {"app": "Notepad"}) == ("Looking at Notepad", "computer.app('Notepad').read()")
    assert step_of("observe", {}) == ("Looking at the screen", "computer.read()")
    assert step_of("act", {"title": "Click Save", "code": "x.click()"}) == ("Click Save", "x.click()")


def test_a_call_that_cannot_run_is_explained_to_codex():
    assert isinstance(step_of("act", {"title": "Click"}), str)
    assert isinstance(step_of("shell", {"command": "dir"}), str)


def test_a_step_answer_becomes_text_and_pictures_with_keys_scrubbed():
    key = "sk-or-v1-" + "a" * 40
    answer = StepAnswer("c1", "ran", ({"type": "text", "text": f"token {key}"},
                                      {"type": "image", "data": "iVBORw0K", "mimeType": "image/png"}))
    items = content_items(answer, Redactor((key,)).scrub)
    assert json.loads(items[0]["text"]) == {"outcome": "ran"}
    assert key not in items[1]["text"]
    assert items[2] == {"type": "inputImage", "imageUrl": "data:image/png;base64,iVBORw0K"}


def test_a_skipped_step_tells_codex_why():
    items = content_items(StepAnswer("c1", "not_run", note="The user chose Skip."), lambda text: text)
    assert json.loads(items[0]["text"]) == {"outcome": "not_run", "note": "The user chose Skip."}


@pytest.mark.parametrize("info, words", [
    ("usageLimitExceeded", "usage limit"),
    ("unauthorized", "not signed in"),
    ("modelNotFound", "Settings → Models"),
])
def test_a_failed_turn_says_what_to_do_and_the_overlay_keeps_it(info, words):
    reason = turn_failure({"status": "failed", "error": {"message": "x", "codexErrorInfo": info}})
    assert words in reason
    assert reason_for(AgentFailed(reason)) == reason


def test_a_used_up_limit_says_when_it_resets():
    reason = turn_failure({"error": {"codexErrorInfo": "usageLimitExceeded"}},
                          {"primary": {"usedPercent": 100, "resetsAt": 4102444800}})
    assert "resets at" in reason


def test_codex_is_found_where_the_user_says_then_on_path_then_in_the_codex_app():
    exists = lambda path: path in {Path("C:/named/codex.exe"), Path("C:/app/codex.exe")}  # noqa: E731
    packaged = lambda: [Path("C:/old/codex.exe"), Path("C:/app/codex.exe")]  # noqa: E731
    find = lambda env, which=lambda _: None: codex_cli.find_codex(env, which, packaged, exists)  # noqa: E731
    assert find({"OPENSKYDIVE_CODEX_PATH": "C:/named/codex.exe"}) == Path("C:/named/codex.exe")
    assert find({"OPENSKYDIVE_CODEX_PATH": "C:/missing/codex.exe"}) is None  # named and missing: not guessed
    assert find({}, which=lambda _: "C:/bin/codex.exe") == Path("C:/bin/codex.exe")
    assert find({}) == Path("C:/app/codex.exe")


def test_the_doctor_says_when_codex_is_missing(monkeypatch):
    monkeypatch.setattr(codex_cli, "find_codex", lambda env: None)
    result = doctor.probe(False, {"OPENSKYDIVE_PROVIDER": "codex"}, lambda name: (_ for _ in ()).throw(ImportError()),
                          lambda request, timeout: b"")
    assert result.model == codex_cli.NOT_FOUND and result.ping is None


# ---- the app server ----


async def test_the_server_is_asked_for_an_isolated_thread_with_only_our_two_tools(stand_in):
    stand_in.script(READ_NOTEPAD)
    overlay = Overlay()
    await overlay.start()
    await overlay.ended()
    await overlay.close()
    (started,) = stand_in.received("thread/start")
    params = started["params"]
    assert params["isolatedDynamicTools"] is True and params["ephemeral"] is True and params["environments"] == []
    assert [tool["name"] for tool in params["dynamicTools"]] == ["observe", "act"]
    assert "sandbox" not in params and "approvalPolicy" not in params
    (initialize,) = stand_in.received("initialize")
    assert initialize["params"]["capabilities"] == {"experimentalApi": True}


async def test_codex_steps_run_on_the_desktop_and_its_answer_ends_the_task(stand_in):
    stand_in.script(READ_NOTEPAD, TYPE_HELLO)
    overlay = Overlay()
    await overlay.start()
    await overlay.ended()
    await overlay.close()
    assert overlay.desk.calls == [("Looking at Notepad", "computer.app('Notepad').read()"),
                                  ("Type Hello World", "computer.app('Notepad').element(2).type_text('Hello World')")]
    assert [e.fields["title"] for e in overlay.of("step")] == ["Looking at Notepad", "Type Hello World"]
    (done,) = overlay.of("done")
    assert done.fields["summary"].startswith("Did it:")
    assert len(stand_in.received("turn/start")) == 1
    replies = [m for m in stand_in.received() if "method" not in m]
    assert json.loads(replies[0]["result"]["contentItems"][0]["text"])["outcome"] == "ran"


async def test_a_risky_step_waits_for_the_user_and_codex_hears_the_skip(stand_in):
    stand_in.script(SEND)
    overlay = Overlay()
    await overlay.start("Reply to Dana")
    await overlay.until(lambda: overlay.of("confirm"))
    assert overlay.desk.calls == []
    await overlay.send("answer", task="t1", id=overlay.of("confirm")[0].fields["id"], allow=False)
    await overlay.ended()
    await overlay.close()
    assert overlay.desk.calls == []
    (reply,) = [m for m in stand_in.received() if "method" not in m]
    assert json.loads(reply["result"]["contentItems"][0]["text"])["outcome"] == "not_run"
    assert reply["result"]["success"] is False


async def test_resuming_after_a_question_was_withdrawn_continues_the_task(stand_in):
    stand_in.script({"tool": "act", "arguments": {"title": "Delete the draft",
                                                 "code": "computer.app('Mail').element(5).click()"}})
    overlay = Overlay()
    await overlay.start("Delete the draft")
    await overlay.until(lambda: overlay.of("confirm"))
    await overlay.send("pause", task="t1")
    # An accepted instruction withdraws the open question. Resume before the driver can send its answer.
    await overlay.send("follow_up", task="t1", text="Check the draft first")
    await overlay.send("resume", task="t1")
    await overlay.until(lambda: len(overlay.of("confirm")) == 2 or overlay.of("done"))
    assert not overlay.of("done")
    (reply,) = [m for m in stand_in.received() if "method" not in m]
    assert json.loads(reply["result"]["contentItems"][0]["text"])["outcome"] == "not_run"
    first, second = stand_in.received("turn/start")
    assert second["params"]["threadId"] == first["params"]["threadId"]
    text = second["params"]["input"][0]["text"]
    assert "resumed" in text and "Look at the screen again" in text
    await overlay.send("answer", task="t1", id=overlay.of("confirm")[-1].fields["id"], allow=False)
    await overlay.ended()
    await overlay.close()
    assert overlay.desk.calls == []
    assert len(overlay.of("done")) == 1


@pytest.mark.parametrize("action", ["resume", "stop"])
async def test_a_turn_that_ends_while_paused_waits_for_the_user(stand_in, action, monkeypatch):
    overlay = Overlay()
    completed = asyncio.Event()
    turn_once = overlay.agent._turn_once

    async def turn(*args):
        summary = await turn_once(*args)
        completed.set()
        return summary

    monkeypatch.setattr(overlay.agent, "_turn_once", turn)
    await overlay.start()
    await overlay.send("pause", task="t1")
    await asyncio.wait_for(completed.wait(), 10)
    assert not overlay.of("done")
    assert len(stand_in.received("turn/start")) == 1
    await overlay.send(action, task="t1")
    await overlay.ended()
    await overlay.close()
    turns = stand_in.received("turn/start")
    if action == "stop":
        assert overlay.of("stopped") and not overlay.of("done")
        assert len(turns) == 1
        assert not stand_in.received("turn/interrupt")  # the turn already ended
    else:
        assert [t["params"]["threadId"] for t in turns] == ["thread-1", "thread-1"]
        text = turns[1]["params"]["input"][0]["text"]
        assert "resumed" in text and "Look at the screen again" in text
        assert overlay.of("done")[0].fields["summary"] == f"Did it: {text}"


async def test_a_pause_cut_and_a_late_instruction_share_the_next_turn(stand_in):
    stand_in.script(READ_NOTEPAD)
    stand_in.set("STAND_IN_STEER_LATE", "1")
    started = asyncio.Event()

    class InterruptedDesk(Desk):
        async def call(self, title, code):
            if not started.is_set():
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    await overlay.send("resume", task="t1")  # before Codex gets the cut step's answer
            return await super().call(title, code)

    overlay = Overlay(desk=InterruptedDesk())
    await overlay.start()
    await asyncio.wait_for(started.wait(), 10)
    assert overlay.agent.steer("Also type Halo")
    await overlay.send("pause", task="t1")
    await overlay.ended()
    await overlay.close()
    first, second = stand_in.received("turn/start")
    text = second["params"]["input"][0]["text"]
    assert "resumed" in text and "Also type Halo" in text
    assert len(overlay.of("done")) == 1


async def test_stopping_interrupts_codexs_turn(stand_in):
    stand_in.script(READ_NOTEPAD, "hang")
    overlay = Overlay()
    await overlay.start()
    await overlay.until(lambda: overlay.desk.calls)
    await overlay.until(lambda: len([m for m in stand_in.received() if "method" not in m]) == 1)
    await overlay.send("stop", task="t1")
    await overlay.until(lambda: overlay.of("stopped"))
    await overlay.until(lambda: stand_in.received("turn/interrupt"))
    await overlay.close()
    assert len(overlay.desk.calls) == 1


async def test_a_new_instruction_goes_to_the_turn_going_on(stand_in):
    stand_in.script(READ_NOTEPAD, "hang")
    overlay = Overlay()
    await overlay.start()
    await overlay.until(lambda: overlay.desk.calls)
    assert overlay.agent.steer("Type Hello Vue instead")
    await overlay.until(lambda: stand_in.received("turn/steer"))
    (steer,) = stand_in.received("turn/steer")
    assert steer["params"]["input"] == [{"type": "text", "text": "Type Hello Vue instead"}]
    assert steer["params"]["expectedTurnId"] == "turn-1"
    await overlay.send("stop", task="t1")
    await overlay.until(lambda: overlay.of("stopped"))
    await overlay.close()


async def test_no_instruction_is_taken_when_no_turn_is_going(stand_in):
    overlay = Overlay()
    assert overlay.agent.steer("anything") is False
    await overlay.close()


async def test_codex_not_signed_in_fails_the_task_with_what_to_do(stand_in):
    stand_in.set("STAND_IN_SIGNED_OUT", "1")
    overlay = Overlay()
    await overlay.start()
    await overlay.ended()
    await overlay.close()
    (failed,) = overlay.of("failed")
    assert failed.fields["reason"] == codex_cli.NOT_SIGNED_IN
    assert overlay.desk.calls == []


async def test_a_used_up_codex_limit_fails_the_task_and_says_so(stand_in):
    stand_in.set("STAND_IN_FAIL", "usageLimitExceeded")
    overlay = Overlay()
    await overlay.start()
    await overlay.ended()
    await overlay.close()
    (failed,) = overlay.of("failed")
    assert "usage limit" in failed.fields["reason"] and "resets at" in failed.fields["reason"]


async def test_a_follow_up_continues_the_same_codex_thread(stand_in):
    stand_in.script(READ_NOTEPAD)
    overlay = Overlay()
    await overlay.start()
    await overlay.ended()
    await overlay.send("follow_up", task="t1", text="Now type Halo", previous_request="x", previous_summary="y")
    await overlay.until(lambda: len(overlay.of("done")) == 2)
    await overlay.close()
    assert len(stand_in.received("thread/start")) == 1
    assert [m["params"]["threadId"] for m in stand_in.received("turn/start")] == ["thread-1", "thread-1"]


async def test_the_server_check_needs_no_model_call(stand_in):
    assert await codex_cli.check({}, start=start_stand_in) is None
    assert not stand_in.received("turn/start")
    stand_in.set("STAND_IN_SIGNED_OUT", "1")
    assert await codex_cli.check({}, start=start_stand_in) == codex_cli.NOT_SIGNED_IN



async def test_an_instruction_too_late_for_the_turn_becomes_the_next_turn(stand_in):
    stand_in.script(READ_NOTEPAD)
    stand_in.set("STAND_IN_STEER_LATE", "1")  # Codex refuses it, as when the turn has just ended
    overlay = Overlay(desk=Desk(slow=0.5))
    await overlay.start()
    await overlay.until(lambda: overlay.desk.calls)
    assert overlay.agent.steer("Also type Halo")
    await overlay.ended()
    await overlay.close()
    turns = stand_in.received("turn/start")
    assert [t["params"]["input"][0]["text"] for t in turns][1:] == ["Also type Halo"]
    assert len(overlay.of("done")) == 1


def test_the_bridge_runs_the_codex_agent_on_its_own_desktop_when_codex_is_the_provider(monkeypatch):
    from openskydive_bridge import __main__ as bridge_main

    monkeypatch.setenv("OPENSKYDIVE_PROVIDER", "codex")
    desk = Desk()
    agent = bridge_main._codex_agent(bridge_main._arguments([]), desk)
    assert isinstance(agent, CodexAgent) and agent._desktop is desk
    assert bridge_main._codex_agent(bridge_main._arguments(["--fake"]), desk) is None  # the demo stays the demo
    monkeypatch.setenv("OPENSKYDIVE_PROVIDER", "openrouter")
    assert bridge_main._codex_agent(bridge_main._arguments([]), desk) is None
