"""The jiuwen agent's hint rail: computer-use's hints after each call, history compacted only between turns."""

from types import SimpleNamespace

import pytest

pytest.importorskip("computer_use_agent")

from computer_use_agent.rails import ComputerUseRail  # noqa: E402
from openjiuwen.core.foundation.llm import AssistantMessage, ToolMessage, UserMessage  # noqa: E402

from openskydive_bridge.jiuwen_rails import HintRail  # noqa: E402

LONG = "x" * 60_000  # three of these pass computer-use's 150k-character budget for tool replies


class Context:
    def __init__(self, messages):
        self.messages = list(messages)
        self.writes = 0

    def get_messages(self):
        return list(self.messages)

    def set_messages(self, messages):
        self.messages = list(messages)
        self.writes += 1


def _history():
    messages = [UserMessage(content="task")]
    for i in range(4):
        messages.append(AssistantMessage(content="", tool_calls=[]))
        messages.append(ToolMessage(content=LONG, tool_call_id=f"t{i}"))
    return messages


def _ctx(context):
    return SimpleNamespace(context=context, inputs=None, extra={})


async def test_computer_uses_own_rail_would_rewrite_this_history_mid_turn():
    """The counterfactual: the rail the default agent cannot remove rewrites earlier replies."""
    context = Context(_history())
    await ComputerUseRail(toolkit=SimpleNamespace(check_desktop=None)).before_model_call(_ctx(context))
    assert context.writes == 1
    assert context.messages[1:] != _history()[1:]


async def test_inside_a_turn_the_history_is_never_rewritten():
    rail = HintRail(toolkit=SimpleNamespace())
    rail._turn_begins = False  # a model call after the turn's first
    context = Context(_history())
    for _ in range(3):
        await rail.before_model_call(_ctx(context))
    assert context.writes == 0
    assert [m.content for m in context.messages] == [m.content for m in _history()]


async def test_a_turn_compacts_once_before_its_first_model_call():
    async def no_check():
        return None

    rail = HintRail(toolkit=SimpleNamespace(check_desktop=no_check))
    await rail.before_invoke(_ctx(None))
    context = Context(_history())
    await rail.before_model_call(_ctx(context))
    await rail.before_model_call(_ctx(context))
    assert context.writes == 1 and rail.compacted_turns == 1
    assert context.messages[-1].content == LONG  # the newest reply stays whole


async def test_a_turn_with_nothing_to_compact_leaves_the_history_alone():
    async def no_check():
        return None

    rail = HintRail(toolkit=SimpleNamespace(check_desktop=no_check))
    await rail.before_invoke(_ctx(None))
    context = Context([UserMessage(content="task"), ToolMessage(content="short", tool_call_id="t")])
    await rail.before_model_call(_ctx(context))
    assert context.writes == 0 and rail.compacted_turns == 0


async def test_screenshots_the_history_no_longer_holds_are_forgotten_between_turns():
    """(review 1, item 13) computer-use's rail keeps each screenshot it saw until its own compaction drops
    it; that compaction runs here once a turn, as the others do."""
    async def no_check():
        return None

    rail = HintRail(toolkit=SimpleNamespace(check_desktop=no_check))
    rail._hints._image_scopes["Image loaded from window: gone"] = ("scope", "data:image/png;base64,AAAA")
    await rail.before_invoke(_ctx(None))
    await rail.before_model_call(_ctx(Context([UserMessage(content="task")])))
    assert rail._hints._image_scopes == {}


@pytest.mark.parametrize("tool, args, reply, hinted, skipped", [
    ("computer_use", {"code": "app.click(element=1)\napp.click(element=2)"}, "ok", True, False),
    ("computer_use", '{"code": "for p in ps:\\n    app.click(at=p)"}', "ok", True, False),  # arguments as JSON text
    ("computer_use", {"code": "app.click(element=1)"}, "ok", False, False),
    ("computer_use", {"code": "app.click(element=1)\napp.click(element=2)"}, "refused, in any words", False, True),
    ("computer_use", {"code": "app.click(element=1)\napp.click(element=2)"}, "Not run: unreadable", False, False),
    ("computer_use", {"code": "app.click(element=1)\napp.click(element=2)"}, "Stopped: you paused", False, False),
    ("computer_use", {"code": "app.click(element=1)\napp.click(element=2)"}, "Stopped after 30 s: ...", False, False),
    ("run_plan", {"code": "app.click(element=1)\napp.click(element=2)"}, "ok", False, False),
])
def test_the_run_plan_hint_is_only_added_to_a_batch_that_ran(tool, args, reply, hinted, skipped):
    from openskydive_bridge.code_loop import BATCH_HINT
    from openskydive_bridge.jiuwen_rails import _hint_run_plan

    message = ToolMessage(content=reply, tool_call_id="t")
    _hint_run_plan(SimpleNamespace(inputs=SimpleNamespace(tool_name=tool, tool_args=args, tool_msg=message),
                                   extra={"_skip_tool": True} if skipped else {}))
    assert message.content == (reply + "\n\n" + BATCH_HINT if hinted else reply)
