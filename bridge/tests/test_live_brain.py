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


def brain(replies, start=False, **env):
    FakeWire.opened = []
    return live_brain.LiveBrain({**ENV, **env}, wire=lambda: FakeWire(replies), start=start)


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
    assert [t["name"] for t in wire.tools] == ["apps", "look", "click", "type", "key", "drag", "scroll", "wait", "steps",
                                                "finish"]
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
    assert ("output", "c2", live_brain.FINISH_LATER) not in sent()  # answered once the action's result is in
    pic = png(60, 40)
    reply = ask(b, history + result("c1", "Saved to disk", pic))
    assert sent()[-4:] == [("output", "c1", "Saved to disk"), ("output", "c2", live_brain.FINISH_LATER),
                           ("picture", pic), ("reply",)]
    assert reply.text == "Check"  # no list was scrolled: no question about its end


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


def test_a_finish_after_a_scroll_is_asked_once_whether_the_list_ended():
    pic = png(10, 10)
    b = brain([[act(1, "look", app=1)], [act(2, "scroll", app=1, title="Down", direction="down")],
               [act(3, "finish", answer="early")], [act(4, "finish", answer="Done")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    reply = ask(b, history + result("c2", "w", png(10, 11)))
    assert ("output", "c3", live_brain.ENDS) in sent() and reply.text == "Done"


def test_a_finish_without_a_scroll_or_after_the_lists_end_is_not_asked():
    b = brain([[act(1, "apps")], [act(2, "finish", answer="Done")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    assert ask(b, history + result("c1", "apps")).text == "Done"
    assert not any(s[0] == "output" and s[2] == live_brain.ENDS for s in sent())
    pic = png(10, 10)
    b = brain([[act(1, "look", app=1)], [act(2, "scroll", app=1, title="Down", direction="down")],
               [act(3, "finish", answer="Done")]])
    ask(b, history)
    history2 = history + result("c1", "w", pic)
    ask(b, history2)
    assert ask(b, history2 + result("c2", "w", pic)).text == "Done"  # the unmoved picture showed the end


def test_a_scroll_that_moves_nothing_is_said_to_be_the_end():
    pic = png(10, 10)
    b = brain([[act(1, "look", app=1)], [act(2, "scroll", app=1, title="Down", direction="down")], [act(3, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    ask(b, history + result("c2", "w", pic))
    assert sent()[-2:] == [("text", live_brain.UNMOVED), ("reply",)]


DONE = "OUTCOME: unconfirmed - may have been delivered.\n\nAction [dispatched]: #1 Window 0 / Element 3 / click."


def test_the_start_lists_the_apps_and_looks_at_the_one_window_without_a_model_call():
    listing = "[app=0 'portal' (running) · 0 windows,\n app=1 'gnome-calculator' (running) · 1 window 'Calculator']"
    pic = png(100, 50)
    b = brain([[act(1, "click", app=1, title="Press 1", element=3)]], start=True)
    history = [SYSTEM, {"role": "user", "content": "Add 2 and 3"}]
    first = ask(b, history).calls[0]
    assert first["args"]["code"] == "print(computer.list_apps())"
    history += result(first["id"], listing)
    second = ask(b, history).calls[0]
    assert second["args"]["code"] == "app = computer.app(1)\napp.read(view=\"both\")"
    history += result(second["id"], "Window 0\n3 button 1", pic)
    reply = ask(b, history)
    assert b.calls == 1 and b.handed == 2 and "computer.app(1)" in reply.calls[0]["args"]["code"]
    s = sent()
    assert s[0] == ("text", "Add 2 and 3")
    assert s[1][0] == "text" and s[1][1].startswith(live_brain.GIVEN["apps"]) and "gnome-calculator" in s[1][1]
    assert s[2] == ("text", live_brain.GIVEN["look"].format(app=1) + "\nWindow 0\n3 button 1")
    assert s[3] == ("picture", pic) and s[4] == ("reply",)
    assert not any(x[0] == "output" for x in s)


def test_the_start_leaves_the_choice_to_the_model_when_two_apps_have_windows():
    listing = "[app=1 'a' (running) · 1 window 'A',\n app=2 'b' (running) · 1 window 'B']"
    b = brain([[act(1, "look", app=2)]], start=True)
    history = [SYSTEM, {"role": "user", "content": "Use B"}]
    first = ask(b, history).calls[0]
    reply = ask(b, history + result(first["id"], listing))
    assert b.calls == 1 and reply.calls[0]["id"] == "c1"


def test_a_title_that_sends_ends_a_group():
    assert live_brain.ends_group("click", {"title": "Submit the form"})
    assert live_brain.ends_group("click", {"title": "Delete 旧草稿"})
    assert not live_brain.ends_group("click", {"title": "Press 7"})
    assert not live_brain.ends_group("key", {"key": "7"}) and live_brain.ends_group("key", {"key": "ctrl+a"})
    assert live_brain.ends_group("type", {"text": "x", "enter": True}) and live_brain.ends_group("scroll", {})


def test_went_through_needs_the_drivers_word():
    assert live_brain.went_through(DONE)
    assert not live_brain.went_through("ComputerUseError: window reference is unknown")
    assert not live_brain.went_through("Not run: the user chose Skip.")
    assert not live_brain.went_through("Stopped: the user paused the task. Action [dispatched]")


def test_pictures_can_be_sent_smaller_as_jpeg_while_points_use_the_drivers_size():
    pil = pytest.importorskip("PIL.Image")
    import io
    buf = io.BytesIO()
    pil.new("RGB", (2000, 1000), "white").save(buf, "PNG")
    big = base64.b64encode(buf.getvalue()).decode()
    small = live_brain.cheaper(big, 1000)
    assert live_brain.picture_size(small) == (1000, 500) and base64.b64decode(small)[:2] == b"\xff\xd8"
    assert live_brain.cheaper(big, 0) == big and live_brain.cheaper("not a picture", 1000) == "not a picture"
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="t", at=[500, 500])]],
              OPENSKYDIVE_BRAIN_PICTURE_MAX="1000")
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    code = ask(b, history + result("c1", "w", big)).calls[0]["args"]["code"]
    assert "(1000, 500)" in code  # 0-1000 grid on the driver's 2000x1000 picture
    assert live_brain.picture_size([x for x in sent() if x[0] == "picture"][0][1]) == (1000, 500)


def steps(i, app, *actions):
    return {"id": f"c{i}", "name": "steps", "args": {"app": app, "actions": list(actions)}}


def test_a_steps_call_takes_only_actions_on_its_app():
    b = brain([[act(1, "look", app=1)], [steps(2, 1, {"do": "look", "title": "x"})], [act(3, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    assert ask(b, history + result("c1", "w", png(10, 10))).calls[0]["id"] == "c3"
    assert any(x[0] == "output" and x[1] == "c2" and x[2].startswith("Not run: steps takes") for x in sent())


def test_several_actions_in_one_reply_run_as_one_call_with_their_titles_and_one_picture():
    pic, older = png(1001, 501), png(1001, 502)
    b = brain([[act(1, "look", app=1)],
               [act(2, "click", app=1, title="Press 1", element=36), act(3, "click", app=1, title="Press 2", element=38),
                act(4, "click", app=1, title="Press =", at=[500, 500])],
               [act(5, "finish", answer="12")]])
    history = [SYSTEM, {"role": "user", "content": "Type 12"}]
    ask(b, history)
    history += result("c1", "w", pic)
    calls = ask(b, history).calls
    assert calls == [{"id": "c2~g", "name": "computer_use", "args": {
        "title": "Press 1; Press 2; Press =",
        "code": "app = computer.app(1)\nimport time\napp.element(36).click()\napp.element(38).click()\n"
                "time.sleep(0.25)\napp.click(at=app.point((500, 250), window=0))\n" + live_brain.AFTER}}]
    history += result("c2~g", DONE) + [{"role": "user", "content": [
        {"type": "text", "text": "Image loaded from mcp: Image 1.1"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + older}},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + pic}}]}]
    assert ask(b, history).text == "12" and b.calls == 3
    s = sent()
    tail = s[s.index(("reply",), 3) + 1:]
    assert tail[:4] == [("output", "c2", live_brain.GROUP_DONE), ("output", "c3", live_brain.GROUP_DONE),
                        ("output", "c4", live_brain.slim(DONE)), ("picture", pic)]
    assert ("picture", older) not in s


def test_a_group_ends_at_an_action_that_changes_the_picture_and_finish_waits():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)],
               [act(2, "type", app=1, title="Type the name", element=5, text="Ada"),
                act(3, "key", app=1, title="Press Enter", key="Return"),
                act(4, "click", app=1, title="Tick", at=[10, 10]), act(5, "finish", answer="done")],
               [act(6, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Fill"}]
    ask(b, history)
    history += result("c1", "w", pic)
    call = ask(b, history).calls[0]
    assert call["id"] == "c2~g" and call["args"]["code"].count("app = computer.app(1)") == 1
    assert 'type_text("Ada")\napp.press_key("Return")' in call["args"]["code"]
    history += result("c2~g", DONE, pic)
    ask(b, history)
    s = sent()
    assert ("output", "c4", live_brain.AFTER_CHANGE.format(title="Press Enter")) in s
    assert ("output", "c5", live_brain.FINISH_LATER) in s


def test_a_step_that_submits_is_held_for_a_call_of_its_own_aimed_at_the_new_picture():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)],
               [act(2, "click", app=1, title="Tick A", element=1), act(3, "click", app=1, title="Tick B", element=2),
                act(4, "click", app=1, title="Submit the form", element=3)],
               [act(5, "click", app=1, title="Submit the form", element=3)],
               [act(6, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", "w", pic)
    first = ask(b, history).calls
    assert [c["id"] for c in first] == ["c2~g"] and first[0]["args"]["title"] == "Tick A; Tick B"
    assert "Submit" not in first[0]["args"]["code"] and "app.read(" in first[0]["args"]["code"]
    history += result("c2~g", DONE, png(100, 101))
    second = ask(b, history).calls
    assert second[0]["id"] == "c5" and second[0]["args"]["title"] == "Submit the form" and b.calls == 3
    history += result("c5", "Not run: the user chose Skip. Do something else, or finish.")
    assert ask(b, history).calls[0]["id"] == "c6"
    s = sent()
    assert ("output", "c3", live_brain.slim(DONE)) in s and ("output", "c4", live_brain.ASK_LATER) in s
    assert ("picture", png(100, 101)) in s
    assert ("output", "c5", "Not run: the user chose Skip. Do something else, or finish.") in s


def test_a_step_the_gate_asks_about_is_never_batched_whatever_its_first_word_or_the_titles_length():
    pic = png(1000, 1000)
    long = "x" * 119
    b = brain([[act(1, "look", app=1)],
               [act(2, "click", app=1, title=long, at=[10, 10]), act(3, "click", app=1, title=long, at=[20, 10]),
                act(4, "click", app=1, title=long, at=[30, 10]), act(5, "click", app=1, title=long, at=[40, 10]),
                act(6, "click", app=1, title="Click the Send button", at=[50, 10])],
               [act(7, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", "w", pic)
    call = ask(b, history).calls[0]
    assert "Send" not in call["args"]["title"] and call["args"]["title"].count(long) == 4
    assert "(50, 10)" not in call["args"]["code"]
    history += result(call["id"], DONE, pic)
    ask(b, history)
    assert ("output", "c6", live_brain.ASK_LATER) in sent()


def test_a_long_group_is_cut_into_calls_of_a_few_actions():
    pic = png(1000, 1000)
    keys = [{"do": "click", "title": f"Press {i}", "element": i} for i in range(1, 11)]
    b = brain([[act(1, "look", app=1)], [steps(2, 1, *keys)], [act(3, "finish", answer="ok")]])
    history = [SYSTEM, {"role": "user", "content": "Type"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ids = []
    for _ in range(3):
        call = ask(b, history).calls[0]
        ids.append(call["id"])
        assert call["args"]["code"].count(".click()") <= live_brain.FUSE_MOST
        history += result(call["id"], DONE, pic)
    assert ids == ["c2~1~g", "c2~5~g", "c2~9~g"] and b.calls == 2
    assert ask(b, history).text == "ok"
    assert sent().count(("picture", pic)) == 2


def test_a_refused_group_call_says_so_and_what_comes_after_it_does_not_run():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)],
               [act(2, "click", app=1, title="Tick A", element=1), act(3, "click", app=1, title="Tick B", element=2),
                act(4, "click", app=1, title="Delete them", element=3)],
               [act(5, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    history += result("c2~g", "Not run: the user chose Skip. Do something else, or finish.")
    assert ask(b, history).calls[0]["id"] == "c5"
    s = sent()
    assert ("output", "c2", live_brain.FUSED_FAILED) in s
    assert ("output", "c3", "Not run: the user chose Skip. Do something else, or finish.") in s
    assert ("output", "c4", live_brain.ASK_LATER) in s


def test_a_new_instruction_stops_a_group():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)],
               [act(2, "click", app=1, title="A", element=1), act(3, "click", app=1, title="Send it", element=2)],
               [act(4, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", "w", pic)
    assert ask(b, history).calls[0]["id"] == "c2"
    history += result("c2", DONE) + [{"role": "user", "content": "Stop that, do X"}]
    assert ask(b, history).calls[0]["id"] == "c4"
    assert ("output", "c3", live_brain.ASK_LATER) in sent() and ("text", "Stop that, do X") in sent()


def test_a_steps_call_is_one_call_answered_once_with_a_line_per_action():
    pic = png(1001, 501)
    b = brain([[act(1, "look", app=1)],
               [steps(2, 1, {"do": "click", "title": "Press 1", "element": 36},
                      {"do": "click", "title": "Press 2", "element": 38},
                      {"do": "click", "title": "Press =", "at": [500, 500]})],
               [act(3, "finish", answer="12")]])
    history = [SYSTEM, {"role": "user", "content": "Type 12"}]
    ask(b, history)
    history += result("c1", "w", pic)
    call = ask(b, history).calls[0]
    assert call["id"] == "c2~1~g" and call["args"]["title"] == "Press 1; Press 2; Press ="
    history += result(call["id"], DONE, pic)
    assert ask(b, history).text == "12"
    outs = [x for x in sent() if x[0] == "output"]
    assert outs == [("output", "c1", "w"), ("output", "c2", "1. Press 1: done.\n2. Press 2: done.\n3. Press =: "
                                            + live_brain.slim(DONE))]
    assert sent().count(("picture", pic)) == 2


def test_a_steps_call_stops_at_enter_and_at_a_failure_and_says_which_did_not_run():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)],
               [steps(2, 1, {"do": "type", "title": "Type Ada", "element": 5, "text": "Ada"},
                      {"do": "key", "title": "Press Enter", "key": "Return"},
                      {"do": "click", "title": "Tick", "at": [10, 10]})],
               [steps(3, 1, {"do": "click", "title": "A", "element": 1}, {"do": "click", "title": "B", "element": 2},
                      {"do": "click", "title": "Submit", "element": 3})],
               [act(4, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Fill"}]
    ask(b, history)
    history += result("c1", "w", pic)
    assert ask(b, history).calls[0]["id"] == "c2~1~g"
    history += result("c2~1~g", DONE, pic)
    assert ask(b, history).calls[0]["id"] == "c3~1~g"
    history += result("c3~1~g", "ComputerUseError: element 2 is gone")
    assert ask(b, history).calls[0]["id"] == "c4"
    outs = {x[1]: x[2] for x in sent() if x[0] == "output"}
    assert outs["c2"].splitlines()[0] == "1. Type Ada: done."
    assert outs["c2"].splitlines()[-1] == "3. Tick: " + live_brain.AFTER_CHANGE.format(title="Press Enter")
    assert outs["c3"].splitlines() == ["1. A: " + live_brain.FUSED_FAILED, "2. B: ComputerUseError: element 2 is gone",
                                       "3. Submit: " + live_brain.ASK_LATER]


def test_an_archive_after_picking_rows_before_any_scroll_is_sent_back_once():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)],
               [steps(2, 1, {"do": "click", "title": "Tick row 1", "at": [10, 10]},
                      {"do": "click", "title": "Tick row 2", "at": [10, 20]})],
               [act(3, "click", app=1, title="归档所选", at=[50, 5])],
               [act(4, "scroll", app=1, title="Scroll down", direction="down")]])
    history = [SYSTEM, {"role": "user", "content": "Archive the unread"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    history += result("c2~1~g", DONE, pic)
    assert ask(b, history).calls[0]["id"] == "c4"
    assert ("output", "c3", live_brain.NOT_SCROLLED) in sent()


def test_a_save_after_picking_is_not_sent_back():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)],
               [steps(2, 1, {"do": "click", "title": "Pick red", "at": [10, 10]},
                      {"do": "click", "title": "Pick the tool", "at": [10, 20]})],
               [act(3, "click", app=1, title="Save the board", at=[50, 5])]])
    history = [SYSTEM, {"role": "user", "content": "Draw"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    history += result("c2~1~g", DONE, pic)
    assert ask(b, history).calls[0]["id"] == "c3"


def test_a_final_answer_that_says_the_result_is_off_is_sent_back_once():
    b = brain([[act(1, "apps")], [act(2, "finish", answer="12 times 7 is 84, but the display reads 91")],
               [act(3, "finish", answer="Still 91: the key does not work")]])
    history = [SYSTEM, {"role": "user", "content": "12*7"}]
    ask(b, history)
    reply = ask(b, history + result("c1", "apps"))
    assert ("output", "c2", live_brain.OFF) in sent() and reply.text == "Still 91: the key does not work"
    b = brain([[act(1, "apps")], [act(2, "finish", answer="已归档 14 项，已读工单未被勾选")]])
    ask(b, history)
    assert ask(b, history + result("c1", "apps")).text.startswith("已归档")


class ConnectionClosedOK(Exception):
    pass


def test_a_connection_the_server_closes_is_opened_again_from_a_record_once():
    pic = png(10, 10)
    b = brain([[act(1, "look", app=1)], ConnectionClosedOK("received 1000 (OK)"), [act(2, "apps")]])
    real = FakeWire.reply

    async def reply(self, region, timeout):
        if self.replies and isinstance(self.replies[0], Exception):
            self.sent.append(("reply",))
            raise self.replies.pop(0)
        return await real(self, region, timeout)

    FakeWire.reply = reply
    try:
        history = [SYSTEM, {"role": "user", "content": "Task"}]
        ask(b, history)
        assert ask(b, history + result("c1", "w", pic)).calls[0]["id"] == "c2"
    finally:
        FakeWire.reply = real
    assert len(FakeWire.opened) == 2
    assert sent(1)[0][1].startswith(live_brain.EARLIER) and ("picture", pic) in sent(1)


def test_an_action_that_just_failed_is_not_run_again_unchanged():
    pic = png(100, 100)
    drag = {"from": [370, 998], "to": [780, 999]}
    b = brain([[act(1, "look", app=1)], [act(2, "drag", app=1, title="Draw", **drag)],
               [act(3, "drag", app=1, title="Draw it", **drag)], [act(4, "drag", app=1, title="Draw", **{
                   "from": [370, 600], "to": [780, 800]})]])
    history = [SYSTEM, {"role": "user", "content": "Draw"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    history += result("c2", "ComputerUseError: coordinates are in the screenshot ruler margin\nEffect: none")
    assert ask(b, history).calls[0]["id"] == "c4"
    assert ("output", "c3", live_brain.REPEATED.format(
        error="ComputerUseError: coordinates are in the screenshot ruler margin")) in sent()


def test_a_click_at_a_point_that_changes_nothing_is_said_so():
    pic = png(10, 10)
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="Tick", at=[300, 500])],
               [act(3, "click", app=1, title="Tick", element=4)], [act(4, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    history += result("c2", DONE, pic)
    ask(b, history)
    assert sent()[-2:] == [("text", live_brain.NO_EFFECT), ("reply",)]
    history += result("c3", DONE, pic)
    ask(b, history)
    assert sent().count(("text", live_brain.NO_EFFECT)) == 1  # an element click is not judged by pixels


def test_a_click_that_changes_nothing_is_told_where_earlier_clicks_worked():
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="Tick row 1", at=[140, 300])],
               [act(3, "click", app=1, title="Tick row 2", at=[190, 340])], [act(4, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Task"}]
    ask(b, history)
    history += result("c1", "w", png(10, 10))
    ask(b, history)
    history += result("c2", DONE, png(10, 11))
    ask(b, history)
    history += result("c3", DONE, png(10, 11))
    ask(b, history)
    assert ("text", live_brain.NO_EFFECT + live_brain.WORKED.format(points="[140, 300]")) in sent()


def test_after_a_driver_reset_the_apps_are_listed_and_looked_at_before_anything_else():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="Press 1", element=1)],
               [act(3, "click", app=1, title="Click the window", at=[50, 50])], [act(4, "click", app=1, title="Press C",
                                                                                     element=9)]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    history += result("c2", "Stopped after 15 s: a computer_use call may not run longer. The code's worker was reset.")
    first = ask(b, history).calls[0]
    assert first["args"]["code"] == "print(computer.list_apps())"
    history += result(first["id"], "[app=1 'gnome-calculator' (running) · 1 windows]")
    look = ask(b, history).calls[0]
    assert look["args"]["code"] == "app = computer.app(1)\napp.read(view=\"both\")" and b.calls == 3
    history += result(look["id"], "Window 0", pic)
    assert ask(b, history).calls[0]["id"] == "c4"
    assert ("output", "c3", live_brain.RELOOKED) in sent()


def test_the_same_actions_giving_the_same_picture_twice_are_said_and_not_run_a_third_time_before_a_look():
    pic, other = png(100, 100), png(100, 101)
    press = lambda i: steps(i, 1, {"do": "click", "title": "1", "element": 1}, {"do": "click", "title": "+", "element": 2})
    b = brain([[act(1, "look", app=1)], [press(2)], [act(3, "click", app=1, title="C", element=9)], [press(4)],
               [press(5)], [act(6, "look", app=1)], [press(7)]])
    history = [SYSTEM, {"role": "user", "content": "Sum"}]
    ask(b, history)
    history += result("c1", "w", pic)
    for call_id, after in (("c2~1~g", other), ("c3", pic), ("c4~1~g", other)):
        assert ask(b, history).calls[0]["id"] == call_id
        history += result(call_id, DONE, after)
    assert ask(b, history).calls[0]["id"] == "c6"  # c5 refused: the same actions, the same picture, twice
    assert ("text", live_brain.SAME_AGAIN) in sent()
    assert ("output", "c5", live_brain.BANNED) in sent()
    history += result("c6", "w", pic)
    assert ask(b, history).calls[0]["id"] == "c7~1~g"


def test_with_the_check_set_a_first_finish_is_sent_back_once_to_compare_with_the_request():
    pic = png(100, 100)
    b = brain([[act(1, "look", app=1)], [act(2, "click", app=1, title="A", element=1)],
               [act(3, "finish", answer="done")], [act(4, "finish", answer="done, A shown")]],
              OPENSKYDIVE_BRAIN_CHECK="1")
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", "w", pic)
    ask(b, history)
    history += result("c2", DONE, pic)
    assert ask(b, history).text == "done, A shown"
    assert ("output", "c3", live_brain.CHECK) in sent()


def test_a_click_on_an_element_labelled_to_send_is_not_batched_whatever_its_title():
    pic = png(100, 100)
    tree = "Window 0\nTree: full\n0 window Mail\n\t7 button Enviar\n\t8 button Bold"
    b = brain([[act(1, "look", app=1)],
               [act(2, "click", app=1, title="Click 8", element=8), act(3, "click", app=1, title="Click 7", element=7)],
               [act(4, "apps")]])
    history = [SYSTEM, {"role": "user", "content": "Go"}]
    ask(b, history)
    history += result("c1", tree, pic)
    call = ask(b, history).calls[0]
    assert call["id"] == "c2" and "element(7)" not in call["args"]["code"]
    history += result("c2", DONE, pic)
    ask(b, history)
    assert ("output", "c3", live_brain.ASK_LATER) in sent()


def test_the_same_actions_asked_for_again_without_a_look_get_a_look_made_for_the_model_not_a_stop():
    pic, other = png(100, 100), png(100, 101)
    press = lambda i: act(i, "click", app=1, title="Tick", at=[50, 50])
    b = brain([[act(1, "look", app=1)], [press(2)], [act(3, "look", app=1)], [press(4)], [press(5)], [press(6)],
               [press(7)]])
    history = [SYSTEM, {"role": "user", "content": "Tick"}]
    ask(b, history)
    history += result("c1", "w", pic)
    for call_id in ("c2", "c3", "c4"):
        assert ask(b, history).calls[0]["id"] == call_id
        history += result(call_id, DONE if call_id != "c3" else "w", pic)
    look = ask(b, history).calls[0]  # c5 refused (told), c6 the same again: a look instead of a stop
    assert look["args"]["code"] == "app = computer.app(1)\napp.read(view=\"both\")"
    assert ("output", "c5", live_brain.BANNED) in sent() and ("output", "c6", live_brain.LOOKED_FOR_YOU) in sent()
    history += result(look["id"], "w", pic)
    assert ask(b, history).calls[0]["id"] == "c7"


def test_a_double_click_is_one_double_click_by_element_or_at_a_point_and_in_steps():
    size = (1000, 1000)
    by_element = live_brain.translate("click", {"app": 1, "title": "Open", "element": 4, "double": True}, size)
    assert "app.element(4).click(ClickOption(count=2))" in by_element["code"]
    at = live_brain.translate("click", {"app": 1, "title": "Select word", "at": [500, 500], "double": True}, size)
    assert "app.click(ClickOption(count=2), at=app.point((500, 500), window=0))" in at["code"]
    single = live_brain.translate("click", {"app": 1, "title": "Tick", "element": 4}, size)
    assert "app.element(4).click()\n" in single["code"]
    assert live_brain._POINTER.match("app.click(ClickOption(count=2), at=app.point((1, 1), window=0))")
    pic = png(1000, 1000)
    b = brain([[act(1, "look", app=1)],
               [steps(2, 1, {"do": "click", "title": "Select 12", "at": [10, 10], "double": True},
                      {"do": "type", "title": "Type 6", "text": "6"})]])
    history = [SYSTEM, {"role": "user", "content": "Edit"}]
    ask(b, history)
    history += result("c1", "w", pic)
    assert "click(ClickOption(count=2), at=" in ask(b, history).calls[0]["args"]["code"]
