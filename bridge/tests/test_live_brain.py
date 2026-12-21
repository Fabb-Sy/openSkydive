"""The multimodal brain (Qwen Omni decides, the agent's computer_use acts), against a fake wire: no network."""
import asyncio
import base64
import json
import struct

import pytest

from openskydive_bridge import live_brain, live_qwen

SYSTEM = {"role": "system", "content": "You are the jiuwen agent (a long prompt the brain does not send)."}
TOOLS = [{"type": "function", "function": {"name": n, "description": "", "parameters": {"type": "object"}}}
         for n in ("computer_use", "run_plan")]
ENV = {"OPENSKYDIVE_BRAIN": "qwen-omni", "DASHSCOPE_API_KEY": "k", "DASHSCOPE_REGION": "cn-beijing",
       "DASHSCOPE_WORKSPACE_ID": "ws-test"}


def png(w, h):
    raw = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00"
    return base64.b64encode(raw + b"\x00" * 32).decode()


def act(i, name, **args):
    return {"id": f"c{i}", "name": name, "args": args}


class FakeWire:
    opened: list["FakeWire"] = []

    def __init__(self, replies):
        self.replies = replies
        self.sent: list[tuple] = []
        self.instructions = None
        self.tools = ()
        FakeWire.opened.append(self)

    async def open(self, instructions, tools):
        self.instructions, self.tools = instructions, tools

    async def text(self, text):
        self.sent.append(("text", text))

    async def output(self, call_id, text):
        self.sent.append(("output", call_id, text))

    async def picture(self, b64):
        self.sent.append(("picture", b64))

    async def reply(self, region, timeout):
        self.sent.append(("reply",))
        item = self.replies.pop(0)
        if isinstance(item, live_brain.Reply):
            return item
        return live_brain.Reply(calls=[dict(c, args=dict(c["args"])) for c in item], usd=0.001, input_tokens=1000)

    async def close(self):
        pass


def brain(replies, **env):
    FakeWire.opened = []
    return live_brain.LiveBrain({**ENV, **env}, wire=lambda: FakeWire(replies))


def ask(b, history):
    return asyncio.run(b.ask(history, TOOLS))


def result(call_id, text, picture=None):
    """The agent's history after running a call: its call, its result, and a read's picture as its own message."""
    out = [{"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": "computer_use", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": call_id, "content": text}]
    if picture:
        out.append({"role": "user", "content": [{"type": "text", "text": "Image loaded from mcp: Image 1.1"},
                                                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + picture}}]})
    return out


def sent(i=0):
    return FakeWire.opened[i].sent


def test_the_model_gets_the_brains_own_prompt_and_actions_not_the_agents():
    b = brain([[act(1, "apps")]])
    reply = ask(b, [SYSTEM, {"role": "user", "content": "Add 2 and 3"}])
    wire = FakeWire.opened[0]
    assert wire.instructions == live_brain.BRAIN_PROMPT and "jiuwen" not in wire.instructions
    assert [t["name"] for t in wire.tools] == ["apps", "look", "click", "type", "key", "drag", "scroll", "wait", "finish"]
    assert sent() == [("text", "Add 2 and 3"), ("reply",)]
    assert reply.calls == [{"id": "c1", "name": "computer_use",
                            "args": {"title": "List the running apps", "code": "print(computer.list_apps())"}}]


def test_actions_become_computer_use_code_on_one_app_ending_with_a_read():
    pic = png(1001, 501)
    b = brain([[act(1, "look", app=2)], [act(2, "click", app=2, title="Tick the first row", at=[100, 500])],
               [act(3, "type", app=2, title="Type Ada", element=65, text='Ada "x"', replace=True, enter=True)],
               [act(4, "drag", app=2, title="Draw the box", **{"from": [0, 0], "to": [1000, 1000]})],
               [act(5, "scroll", app=2, title="Scroll down", direction="down", at=[500, 500], pages=3)],
               [act(6, "key", app=2, title="Press Enter", key="Return")]])
    history = [SYSTEM, {"role": "user", "content": "Do it"}]
    look = ask(b, history).calls[0]["args"]
    assert look == {"title": "Look at the window", "code": "app = computer.app(2)\napp.read(view=\"both\")"}
    history += result("c1", "Window 0 ... Tree: full", pic)
    click = ask(b, history).calls[0]["args"]
    assert click["title"] == "Tick the first row"
    assert click["code"] == ("app = computer.app(2)\napp.click(at=app.point((100, 250), window=0))\n"
                             "import time\ntime.sleep(0.5)\napp.read(view=\"both\", window=0)")
    history += result("c2", "ok", pic)
    typed = ask(b, history).calls[0]["args"]["code"]
    assert 'app.element(65).type_text("Ada \\"x\\"", replace=True)\napp.element(65).press_key("Return")' in typed
    history += result("c3", "ok", pic)
    assert "app.drag(app.point((0, 0), window=0), app.point((1000, 500), window=0), window=0)" in \
        ask(b, history).calls[0]["args"]["code"]
    history += result("c4", "ok", pic)
    assert 'app.scroll("down", at=app.point((500, 250), window=0), pages=0.6)' in ask(b, history).calls[0]["args"]["code"]
    history += result("c5", "ok", pic)
    assert 'app.press_key("Return")' in ask(b, history).calls[0]["args"]["code"]


def test_results_go_back_as_outputs_with_the_picture_and_the_drivers_coding_advice_left_out():
    pic = png(10, 10)
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="t", element=3)]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    ask(b, history + result("c1", "Window 0\nApp click: computer.app(...).click(at=p)\n3 button Save", pic))
    assert sent()[2:] == [("output", "c1", "Window 0\n3 button Save"), ("picture", pic), ("reply",)]


def test_pointing_needs_a_picture_of_that_app_and_a_target():
    b = brain([[act(1, "click", app=1, title="t", at=[5, 5])], [act(2, "click", app=1, title="t")],
               [act(3, "look", app=1)]])
    reply = ask(b, [SYSTEM, {"role": "user", "content": "Go"}])
    assert ("output", "c1", live_brain.NO_PICTURE) in sent() and ("output", "c2", live_brain.NO_TARGET) in sent()
    assert reply.calls[0]["id"] == "c3"


def test_a_magnified_crop_is_not_what_points_are_measured_on():
    b = brain([[act(1, "look", app=1)], [act(2, "look", app=1)], [act(3, "click", app=1, title="t", at=[500, 500])]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", "Window 0", png(1001, 501))
    ask(b, history)
    history += result("c2", "Point preview (5, 5). This is a 3x magnified crop.") + [
        {"role": "user", "content": [{"type": "text", "text": "Image loaded from mcp: Point preview, 3x magnified crop"},
                                     {"type": "image_url", "image_url": {"url": "data:image/png;base64," + png(201, 201)}}]}]
    assert "(500, 250)" in ask(b, history).calls[0]["args"]["code"]


def test_words_without_a_call_are_nudged_then_finish_gives_the_answer():
    b = brain([live_brain.Reply(text="I will do it", input_tokens=10), [act(1, "finish", answer="Done: 5")]])
    reply = ask(b, [SYSTEM, {"role": "user", "content": "Task"}])
    assert ("text", live_brain.NUDGE) in sent()
    assert reply.calls == [] and reply.text == "Done: 5"


@pytest.mark.parametrize("after_look", [False, True])
def test_finish_alongside_an_action_waits_for_the_result(after_look):
    click = act(1, "click", app=1, title="Save", element=3)
    finish = act(2, "finish", answer="Already saved")
    mixed = [finish, click] if after_look else [click, finish]
    replies = [[act(0, "look", app=1)]] if after_look else []
    b = brain(replies + [mixed, [act(3, "finish", answer="Check")], [act(4, "finish", answer="Saved")]])
    history = [SYSTEM, {"role": "user", "content": "Save the file"}]
    if after_look:
        ask(b, history)
        history += result("c0", "3 button Save", png(50, 30))
    reply = ask(b, history)
    assert not reply.text
    assert [(c["id"], c["name"]) for c in reply.calls] == [("c1", "computer_use")]
    assert ".click(" in reply.calls[0]["args"]["code"]
    assert sent()[-1][:2] == ("output", "c2")
    pic = png(60, 40)
    reply = ask(b, history + result("c1", "Saved to disk", pic))
    assert sent()[-5:] == [("output", "c1", "Saved to disk"), ("picture", pic), ("reply",),
                           ("output", "c3", live_brain.ENDS), ("reply",)]
    assert [e[1] for e in sent() if e[0] == "output" and e[1] in ("c1", "c2")] == ["c2", "c1"]
    assert reply.text == "Saved"


def test_finish_cannot_hide_a_refused_action():
    b = brain([[act(1, "click", app=1, title="Save"), act(2, "finish", answer="Saved")],
               [act(3, "look", app=1)]])
    reply = ask(b, [SYSTEM, {"role": "user", "content": "Save the file"}])
    assert ("output", "c1", live_brain.NO_TARGET) in sent()
    assert not reply.text and reply.calls[0]["id"] == "c3"


def test_after_finish_a_follow_up_answers_the_finish_call_first():
    b = brain([[act(1, "finish", answer="Done")], [act(2, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    ask(b, history + [{"role": "assistant", "content": "Done"}, {"role": "user", "content": "Now 4+4"}])
    assert sent()[2:] == [("output", "c1", "Finished."), ("text", "Now 4+4"), ("reply",)]


@pytest.mark.parametrize("reopen", [False, True])
def test_steering_keeps_the_goal_and_progress_with_the_new_colour(reopen):
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="选蓝色", element=3)]])
    goal = "用红色画框并保存"
    change = "换成屏幕上方那个蓝色的圆点"
    history = [SYSTEM, {"role": "user", "content": preamble_act() + goal}]
    ask(b, history)
    if reopen:
        asyncio.run(b.close())
    pic = png(30, 20)
    history += result("c1", "3 button Blue", pic)
    history.append({"role": "user", "content": "[STEERING] " + change})
    ask(b, history)
    events = sent(-1)
    update = next(e[1] for e in events if e[0] == "text" and change in e[1])
    assert goal in update and "Give each computer_use" not in update
    assert events.index(("picture", pic)) < events.index(("text", update))
    assert any("3 button Blue" in e[-1] for e in events)
    assert history[-1]["content"] == "[STEERING] " + change


def test_a_late_change_supersedes_finish_and_keeps_the_current_goal():
    b = brain([[act(1, "finish", answer="Done")], [act(2, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Draw a box and save it"}]
    ask(b, history)
    ask(b, history + [{"role": "assistant", "content": "Done"},
                      {"role": "user", "content": "[STEERING] Use blue"}])
    assert sent()[2][:2] == ("output", "c1") and sent()[2][2] != "Finished."
    assert "Draw a box and save it" in sent()[3][1] and "Use blue" in sent()[3][1]


def test_a_rewritten_history_reopens_from_a_record_with_the_last_picture():
    b = brain([[act(1, "look", app=1)], [act(9, "apps")]])
    ask(b, [SYSTEM, {"role": "user", "content": "The task"}])
    pic = png(10, 10)
    ask(b, [SYSTEM, {"role": "user", "content": "The task (compressed)"}, *result("c1", "tree", pic)])
    assert len(FakeWire.opened) == 2
    s = sent(1)
    assert s[0][0] == "text" and s[0][1].startswith(live_brain.EARLIER) and "[you: look]" in s[0][1]
    assert s[1] == ("picture", pic) and s[2] == ("text", live_brain.CONTINUE)


def test_a_grown_context_or_too_many_pictures_reopens():
    b = brain([live_brain.Reply(calls=[act(1, "apps")], input_tokens=live_brain.REOPEN_AT + 1),
               live_brain.Reply(text="Done: listed apps"), [act(2, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    ask(b, history + result("c1", "apps"))
    assert len(FakeWire.opened) == 2
    replies = [[act(i, "look", app=1)] for i in range(1, 9)]
    replies.insert(live_brain.PICTURES_AT + 1, live_brain.Reply(text="note"))
    b = brain(replies)
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    for i in range(1, live_brain.PICTURES_AT + 2):
        history += result(f"c{i}", "w", png(10, 10))
        ask(b, history)
    assert len(FakeWire.opened) == 2


def test_the_spend_cap_stops_the_next_call():
    b = brain([live_brain.Reply(calls=[act(1, "apps")], usd=0.6, input_tokens=5)], OPENSKYDIVE_BRAIN_CAP_USD="0.5")
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    with pytest.raises(live_brain.SpendCapped):
        ask(b, history + result("c1", "apps"))


def test_the_log_has_no_text(tmp_path):
    log = tmp_path / "brain.jsonl"
    b = brain([[act(1, "type", app=1, title="secret title", text="secret")]], OPENSKYDIVE_BRAIN_LOG=str(log))
    ask(b, [SYSTEM, {"role": "user", "content": "secret task"}])
    assert "secret" not in log.read_text()


def test_choice_and_relay_address_are_checked():
    assert live_brain.chosen({"OPENSKYDIVE_BRAIN": "qwen-omni"}) and not live_brain.chosen({})
    with pytest.raises(ValueError):
        live_brain.chosen({"OPENSKYDIVE_BRAIN": "gemini-live"})
    assert live_qwen.address({"OPENSKYDIVE_QWEN_URL": "ws://127.0.0.1:18521/api-ws/v1/realtime?model=m"})
    with pytest.raises(ValueError):
        live_qwen.address({"OPENSKYDIVE_QWEN_URL": "wss://example.com/api-ws/v1/realtime?model=m"})


def test_picture_size_reads_png_and_jpeg_headers():
    assert live_brain.picture_size(png(1344, 938)) == (1344, 938)
    jpeg = b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 4) + b"\x00\x00" + b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 720, 1024)
    assert live_brain.picture_size(base64.b64encode(jpeg + b"\x00" * 20).decode()) == (1024, 720)


def test_a_tree_is_slimmed_for_the_model_its_numbers_kept():
    tree = ("0 window Page, Value: ￼, Secondary Actions: doDefault, showContextMenu\n"
            "\t1 button (hidden) Close, Value: \"\", Secondary Actions: showContextMenu\n"
            "\t\t2 static text (hidden) x\n"
            "\t3 button Save, Secondary Actions: showContextMenu\n"
            "\t\tToolbar: 4 toolbar (hidden) Value: ￼\n"
            "\t\t\t5 button (hidden) Back\n"
            "\t6 text field Name, Value: \"Ada\"")
    assert live_brain.slim(tree).splitlines() == ["0 window Page", "\t3 button Save", "\t6 text field Name, Value: \"Ada\""]


def test_the_agent_must_offer_computer_use():
    b = brain([])
    with pytest.raises(RuntimeError):
        asyncio.run(b.ask([SYSTEM, {"role": "user", "content": "x"}], [TOOLS[1]]))


def test_brain_client_hands_the_agent_computer_use_calls():
    pytest.importorskip("openjiuwen")
    b = brain([[act(1, "apps")]])
    client = live_brain.BrainClient(b)
    msg = asyncio.run(client.invoke([{"role": "system", "content": "S"}, {"role": "user", "content": "T"}], tools=TOOLS))
    assert msg.tool_calls[0].name == "computer_use"
    assert json.loads(msg.tool_calls[0].arguments)["code"] == "print(computer.list_apps())"


def test_an_app_without_a_window_is_refused_once_then_allowed():
    listing = ("[app=0 'portal' (running) · 0 windows,\n app=1 'gnome-calculator' (running) · 1 window 'Calculator',\n"
               " app=2 'Calculator']")
    b = brain([[act(1, "apps")], [act(2, "look", app=2)], [act(3, "look", app=1)], [act(4, "look", app=2)]])
    history = [SYSTEM, {"role": "user", "content": "Use the calculator"}]
    ask(b, history)
    history += result("c1", listing)
    reply = ask(b, history)
    assert ("output", "c2", live_brain.NOT_RUNNING.format(app=2)) in sent() and "computer.app(1)" in reply.calls[0]["args"]["code"]
    history += result("c3", "w", png(10, 10))
    assert "computer.app(2)" in ask(b, history).calls[0]["args"]["code"]


def test_the_drivers_unconfirmed_paragraph_is_shortened():
    text = "OUTCOME: unconfirmed - the input may already have been delivered; never repeat.\n\nWindow 0: x"
    assert live_brain.slim(text).splitlines()[0] == "Sent. The picture below shows the window after it."


def test_a_record_shows_the_models_own_points_not_the_pixels_they_became():
    pic = png(1001, 501)
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="Tick", at=[100, 500])], [act(3, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    history += result("c1", "w", pic)
    code = ask(b, history).calls[0]["args"]["code"]
    history += [{"role": "assistant", "content": "", "tool_calls": [{"id": "c2", "type": "function", "function": {
        "name": "computer_use", "arguments": json.dumps({"title": "Tick", "code": code})}}]},
        {"role": "tool", "tool_call_id": "c2", "content": "ok"}]
    ask(b, [SYSTEM, {"role": "user", "content": "Task (compressed)"}] + history[2:])
    record = sent(1)[0][1]
    assert '"at": [100, 500]' in record and "(100, 250)" not in record


def test_before_reopening_the_model_writes_a_note_that_the_new_connection_gets():
    pic = png(10, 10)
    b = brain([live_brain.Reply(calls=[act(1, "look", app=1)], input_tokens=live_brain.REOPEN_AT + 1),
               live_brain.Reply(text="Ticked rows 1-6; rows below remain."), [act(2, "apps")]])
    history = [SYSTEM, {"role": "user", "content": preamble_act() + "Tick the unread rows"}]
    ask(b, history)
    assert sent(0)[0] == ("text", "Tick the unread rows")
    ask(b, history + result("c1", "w", pic))
    old = sent(0)
    assert ("output", "c1", "w") in old and ("picture", pic) in old and ("text", live_brain.NOTE) in old
    record = sent(1)[0][1]
    assert live_brain.YOUR_NOTE in record and "Ticked rows 1-6" in record and "Give each computer_use" not in record


def preamble_act():
    from openskydive_bridge import preamble
    return preamble.mode_preamble("act") + "\n\n"


def test_the_first_finish_after_acting_is_asked_once_whether_the_list_ended():
    b = brain([[act(1, "apps")], [act(2, "finish", answer="early")], [act(3, "finish", answer="Done")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    reply = ask(b, history + result("c1", "apps"))
    assert ("output", "c2", live_brain.ENDS) in sent() and reply.text == "Done"


def test_a_scroll_that_moves_nothing_is_said_to_be_the_end():
    pic = png(10, 10)
    b = brain([[act(1, "look", app=1)], [act(2, "scroll", app=1, title="Down", direction="down")], [act(3, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    ask(b, history + result("c2", "w", pic))
    assert sent()[-2:] == [("text", live_brain.UNMOVED), ("reply",)]
