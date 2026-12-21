"""Windows background actions, with the same fake desktop as driven tasks."""

import json

import pytest

from openskydive_bridge import alongside
from openskydive_bridge.code_check import check
from openskydive_bridge.scope import OneApp

from .test_codex_agent import Overlay, TYPE_HELLO, stand_in  # noqa: F401 - fixture
from .test_driving import Desk, Driven

BUTTON = "computer.app(3).element(7).perform_action('Invoke.Invoke')"


@pytest.fixture(autouse=True)
def windows(monkeypatch):
    monkeypatch.setattr(alongside, "WINDOWS", True)
    monkeypatch.setenv("OPENSKYDIVE_WORK_ALONGSIDE", "1")


@pytest.mark.parametrize("code", [
    "computer.app(0).read(allow_foreground=False)", "computer.app('Mail').element(0).read()",
    "print(computer.list_apps())", "computer.read()", "computer.app(3).read(view='both')",
    "computer.app(window_title='Inbox').read()", "computer.app(3).element(7).read_text()",
    "computer.app(3).element(7).type_text('new value', replace=True)",
    "computer.app(3).element(7).scroll('down')",
    *(f"computer.app(3).element(7).perform_action({action!r})" for action in sorted(alongside.ACTIONS)),
])
async def test_direct_background_calls_reach_the_desktop(code):
    driven = Driven()
    await driven.begin()
    await driven.step(("Change the view", code))
    assert (await driven.answered(1)).outcome == "ran"
    assert driven.desk.calls == [("Change the view", code)]
    assert not driven.of("keys")
    await driven.session.close()


@pytest.mark.parametrize("code", [
    BUTTON.replace("(7)", "(0x7)"), BUTTON.replace(".perform", ". perform"),
    "computer.click(at=(4, 5))", "computer.press_key('enter')", "computer.app(3).element(7).click()",
    "computer.app(3).element(7).focus()", "computer.app(3).element(7).type_text('x')",
    "computer.app(3).element(7).paste('x')", "computer.app(3).read(allow_foreground=True)",
    "computer.app('Mail').read()", "computer.app('Mail').reopen()", "computer.app(3).drag((1,2), (3,4))",
    "computer.app(3).element(7).perform_action('Window.Close')", "f = computer.click; f(at=(4, 5))",
    "computer.app(3).element(7).type_text(computer.click(), replace=True)",
    "computer.app(3).element(7).type_text('x', replace=False)", "computer.app(3).read(**opts)",
    "computer.app(3).read(view=computer.click(),view='both')", BUTTON + "; computer.click()", "computer.(",
])
async def test_foreground_launch_and_indirect_calls_require_a_handoff(code):
    driven = Driven()
    await driven.begin()
    await driven.step(("Look", code))
    answer = await driven.answered(1)
    assert answer.outcome == "not_run" and answer.note.startswith("This step needs your mouse or keyboard:")
    assert not driven.desk.calls and not driven.of("confirm")
    await driven.session.close()


async def test_the_observed_label_still_asks_before_a_risky_invoke():
    class Mail(Desk):
        async def call(self, title, code):
            self.calls.append((title, code))
            return {"content": [{"type": "text", "text": "Tree: full\n7 button Delete\n"}]}

    driven = Driven(desk=Mail())
    await driven.begin()
    read = ("Look", "computer.app(3).read()")
    await driven.step(read)
    await driven.answered(1)
    await driven.step(("Continue", BUTTON), 2)
    await driven.until(lambda: driven.of("confirm"))
    assert driven.desk.calls == [read]
    await driven.session.close()


async def test_only_the_shared_window_can_be_used_in_private_mode():
    driven = Driven(scope=OneApp("Mail"))
    await driven.begin()
    for i, code in enumerate(["computer.read()", "computer.app('Other').read(window=2)", BUTTON], 1):
        await driven.step(("Look", code), i)
        assert "Private mode" in (await driven.answered(i)).note
    read = ("Look", "computer.app('Mail').read(window=2)")
    await driven.step(read, 4)
    assert (await driven.answered(4)).outcome == "ran"
    assert driven.desk.calls == [read]
    await driven.session.close()


@pytest.mark.parametrize("stop", [True, False])
async def test_stop_or_skip_during_an_approval_never_invokes_the_button(stop):
    driven = Driven()
    await driven.begin()
    await driven.step(("Delete the message", BUTTON))
    await driven.until(lambda: driven.of("confirm"))
    if stop:
        await driven.send("stop", task="t1")  # same command as Esc Esc
        assert (await driven.answered(1)).outcome == "stopped"
    else:
        await driven.send("answer", task="t1", id=driven.of("confirm")[0].fields["id"], allow=False)
        assert "Skip" in (await driven.answered(1)).note
    assert not driven.desk.calls
    await driven.session.close()


async def test_codex_gets_the_handoff_and_can_use_a_named_action(stand_in):
    stand_in.script(TYPE_HELLO, {"tool": "act", "arguments": {"title": "Show details", "code": BUTTON}})
    overlay = Overlay()
    await overlay.start()
    await overlay.ended()
    await overlay.close()
    assert "Work alongside is on" in stand_in.received("thread/start")[0]["params"]["baseInstructions"]
    replies = [json.loads(m["result"]["contentItems"][0]["text"]) for m in stand_in.received() if "method" not in m]
    assert replies[0]["outcome"] == "not_run" and "mouse or keyboard" in replies[0]["note"]
    assert replies[1]["outcome"] == "ran"
    assert overlay.desk.calls == [("Show details", BUTTON)]


def test_both_desktop_connections_disable_global_input(monkeypatch):
    pytest.importorskip("computer_use_agent")
    from openskydive_bridge import driver_patches
    from openskydive_bridge.real_agent import RealAgent
    from openskydive_bridge.real_desktop import ComputerUseDesktop

    monkeypatch.setattr(driver_patches, "require", lambda: None)
    for enabled, flag in [("1", "--no-allow-global-input"), ("0", "--allow-global-input")]:
        monkeypatch.setenv("OPENSKYDIVE_WORK_ALONGSIDE", enabled)
        for config in (ComputerUseDesktop()._connected().config, RealAgent({})._config().mcp_config()):
            assert flag in config.args
            assert config.env.get("COMPUTER_USE_EXPERIENCE_DISABLED") == ("1" if enabled == "1" else None)


@pytest.mark.parametrize("classic", [True, False])
async def test_the_builtin_agents_explain_the_limit_and_cannot_bypass_it(classic):
    pytest.importorskip("computer_use_agent")
    from openskydive_bridge.jiuwen_agent import JiuwenAgent
    from openskydive_bridge.real_agent import RealAgent
    from .jiuwen_stand_ins import Connection, ScriptedModel, text_reply, tool_reply

    model = ScriptedModel([tool_reply(("computer_use", TYPE_HELLO["arguments"])), text_reply("Please take over.")])
    agent = (RealAgent if classic else JiuwenAgent)(model.env)
    connection = Connection()

    async def unexpected(*args, **kwargs):
        pytest.fail("the keyboard step reached authorization")

    try:
        agent._agent = agent._build()
        agent._agent.toolkit.connection = connection
        await agent.run("Type something", "c", lambda *args: None, unexpected)
    finally:
        await agent.close()
        model.close()
    assert not connection.calls
    request = model.requests[0]
    assert any("Work alongside is on" in m["content"] for m in request["messages"] if m["role"] == "system")
    assert {t["function"]["name"] for t in request["tools"]} == {"computer_use", "computer_use_reset"}


def test_off_or_outside_windows_keeps_the_regular_rules(monkeypatch):
    monkeypatch.setattr(alongside, "WINDOWS", False)
    assert check("computer.press_key('enter')") is None
    monkeypatch.setattr(alongside, "WINDOWS", True)
    monkeypatch.setenv("OPENSKYDIVE_WORK_ALONGSIDE", "0")
    assert check("computer.app('Mail').read()") is None
    assert check("computer.press_key('enter')") is None
