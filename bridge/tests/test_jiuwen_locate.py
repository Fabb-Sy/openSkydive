"""The jiuwen agent offers locate only where a local model can run, and asks the model exactly as before otherwise."""

import base64
import json
from io import BytesIO

import pytest
from PIL import Image

pytest.importorskip("computer_use_agent", reason="the jiuwen agent needs computer-use; CI installs only .[dev,mcp]")
pytest.importorskip("openjiuwen", reason="the jiuwen agent needs openJiuwen; CI installs only .[dev,mcp]")

from openskydive_bridge import jiuwen_local_tools, locate_model  # noqa: E402
from openskydive_bridge.jiuwen_agent import JiuwenAgent  # noqa: E402
from openskydive_bridge.locate import PROMPT_SECTION as LOCATE_SECTION  # noqa: E402
from openskydive_bridge.locate_model import Located, Unavailable  # noqa: E402
from openskydive_bridge.plan_steps import PROMPT_SECTION as PLAN_SECTION  # noqa: E402

from .jiuwen_stand_ins import Connection, ScriptedModel, text_reply, tool_reply  # noqa: E402

FAST_PATH_TOOLS = ["computer_use", "computer_use_reset", "run_plan"]


class Model:
    name = "stand-in"

    def __init__(self):
        self.asked = []

    def locate(self, image, description):
        self.asked.append((image.size, description))
        return Located(40, 30, 0.8)


class PictureConnection(Connection):
    """A driver connection whose reads of a window come back with a picture."""

    async def call(self, name, inputs):
        from mcp.types import CallToolResult, ImageContent, TextContent

        self.calls.append((name, dict(inputs)))
        out = BytesIO()
        Image.new("RGB", (120, 80), (250, 250, 250)).save(out, "PNG")
        return CallToolResult(isError=False, content=[
            TextContent(type="text", text="Image 1.1\nImage: window 120x80 px\nonScreen=true; ownerForeground=false."),
            ImageContent(type="image", mimeType="image/png", data=base64.b64encode(out.getvalue()).decode()),
        ])


async def _first_request(env_extra: dict, backend=None, monkeypatch=None) -> dict:
    if backend is not None:
        monkeypatch.setattr(jiuwen_local_tools, "choose", lambda env: backend)
    model = ScriptedModel([text_reply("Nothing to do.")])
    agent = JiuwenAgent({**model.env, **env_extra})
    agent._build()
    agent._agent.toolkit.connection = Connection()
    try:
        await agent.run("Say hello", "c1", lambda kind, data: None, _allow)
    finally:
        await agent.close()
        model.close()
    return model.requests[0]


async def _allow(title, code):
    return None


def _system(request: dict) -> str:
    return "\n".join(m["content"] for m in request["messages"] if m["role"] == "system")


async def test_without_a_local_model_the_tools_and_prompt_are_the_fast_paths(monkeypatch):
    off = await _first_request({})  # the stand-in env turns locate off
    unavailable = await _first_request({"OPENSKYDIVE_LOCATE": ""}, Unavailable("no backend"), monkeypatch)
    assert [t["function"]["name"] for t in off["tools"]] == FAST_PATH_TOOLS
    assert "## locate" not in _system(off) and PLAN_SECTION.strip() in _system(off)
    assert json.dumps(unavailable["tools"]) == json.dumps(off["tools"])
    assert _system(unavailable) == _system(off)


async def test_with_a_local_model_locate_is_offered_with_its_prompt(monkeypatch):
    request = await _first_request({"OPENSKYDIVE_LOCATE": ""}, Model(), monkeypatch)
    assert [t["function"]["name"] for t in request["tools"]] == [*FAST_PATH_TOOLS, "locate"]
    system = _system(request)
    assert LOCATE_SECTION.strip() in system and system.index("## locate") > system.index("## run_plan")


async def test_a_locate_call_reads_the_window_through_the_bridge_and_answers_a_point(monkeypatch):
    backend = Model()
    monkeypatch.setattr(jiuwen_local_tools, "choose", lambda env: backend)
    model = ScriptedModel([
        tool_reply(("locate", {"app": "Calculator", "target": "the 7 key"})),
        text_reply("Found it."),
    ])
    agent = JiuwenAgent({**model.env, "OPENSKYDIVE_LOCATE": ""})
    agent._build()
    connection = PictureConnection()
    agent._agent.toolkit.connection = connection
    asked = []

    async def allow(title, code):
        asked.append((title, code))

    try:
        assert await agent.run("Where is 7?", "c2", lambda kind, data: None, allow) == "Found it."
    finally:
        await agent.close()
        model.close()
    code = 'computer.app("Calculator").read(view="image")'
    keep = 'osd_locate_1 = computer.app("Calculator").point((40, 30))'
    from openskydive_bridge.point_check import MARK, check_code

    mark = asked[-1][1].split("print(")[1].split("'")[1]  # a new random marker each check
    assert mark.startswith(MARK) and len(mark) == len(MARK) + 32
    check = check_code("Calculator", mark)
    assert asked == [("Look at the app", code), ("Keep the point", keep), ("Check the point", check)]
    assert connection.calls == [("computer_use", {"title": "Look at the app", "code": code}),
                                ("computer_use", {"title": "Keep the point", "code": keep}),
                                ("computer_use", {"title": "Check the point", "code": check})]
    assert backend.asked == [((120, 80), "the 7 key")]
    tool_messages = [m for m in model.requests[1]["messages"] if m["role"] == "tool"]
    assert "(40, 30)" in tool_messages[-1]["content"] and "click(at=osd_locate_1)" in tool_messages[-1]["content"]


async def test_a_refused_read_reaches_neither_the_driver_nor_the_model(monkeypatch):
    backend = Model()
    monkeypatch.setattr(jiuwen_local_tools, "choose", lambda env: backend)
    model = ScriptedModel([tool_reply(("locate", {"app": "Mail", "target": "Send"})), text_reply("ok")])
    agent = JiuwenAgent({**model.env, "OPENSKYDIVE_LOCATE": ""})
    agent._build()
    connection = PictureConnection()
    agent._agent.toolkit.connection = connection

    async def refuse(title, code):
        return "Not run: Mail is not shared in Private mode."

    try:
        await agent.run("Find Send", "c3", lambda kind, data: None, refuse)
    finally:
        await agent.close()
        model.close()
    assert connection.calls == [] and backend.asked == []


def test_preload_is_off_by_default_and_loads_in_the_background_when_on():
    loads = []
    backend = locate_model.OnFirstUse("stand-in", lambda: loads.append(1) or Model())
    assert locate_model.preload({}, backend) is None and loads == []
    thread = locate_model.preload({"OPENSKYDIVE_LOCATE_PRELOAD": "1"}, backend)
    thread.join(1)
    assert loads == [1] and backend.loaded
    assert locate_model.preload({"OPENSKYDIVE_LOCATE_PRELOAD": "1"}, Model()) is None  # nothing to load

