"""Planner, observation and step loop without network, model or driver."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from openskydive.actions import Action
from openskydive.planner import (
    ACT_TOOL, Planner, Reply, Step, compact_tree, make_observation, run_task, validate, InvalidAction,
)
from openskydive.planner.observe import decode_png_size, encode_png, downscale

HERE = Path(__file__).parent
SAFARI = (HERE / "tree_safari_dry_page.txt").read_text()
CALC = (HERE / "tree_calculator.txt").read_text()

# ---- observation ----------------------------------------------------------------------------


def test_compact_tree_keeps_actionable_ids_and_drops_noise():
    text, ids = compact_tree(SAFARI)
    assert {"8", "10", "14", "16", "18", "21", "22"} <= ids  # name, password, fruits, submit, delete
    assert "Secondary Actions" not in text and "computer.app(" not in text and "Read notes" not in text
    assert len(text) < len(SAFARI)
    text, ids = compact_tree(CALC)
    assert {"89", "93", "108"} <= ids and "Help:" not in text


def test_selector_from_tree_header():
    assert OBS.selector == SEL and OBS.element_id("16") == f"{SEL}#16"
    assert make_observation("App: x\n0 standard window").element_id("0") == "0"


def test_compact_tree_cap():
    text, ids = compact_tree(SAFARI, cap=400)
    assert len(text) <= 400 + 40 and "more lines trimmed" in text
    assert "45" not in ids  # trimmed elements are not offered


class FakeFrame:
    def __init__(self, h=300, w=500, value=0):
        self.pixels = np.full((h, w, 4), value, dtype=np.uint8)

    def to_point(self, px, py):  # 2x display, region origin (100, 50)
        return (100 + px / 2, 50 + py / 2)


def test_screenshot_policy_and_png():
    frame = FakeFrame(1107, 1710)
    obs = make_observation(SAFARI, frame, screenshot="always")
    assert obs.image_png.startswith(b"\x89PNG") and max(obs.image_size) <= 1024
    assert decode_png_size(obs.image_png) == obs.image_size
    assert make_observation(SAFARI, frame, screenshot="thin").image_png is None  # rich tree
    assert make_observation("App: x\n0 standard window", frame, screenshot="thin").image_png is not None
    assert make_observation(SAFARI, frame, screenshot="never").image_png is None
    s = obs.summary()
    assert set(s["image"]) == {"size", "bytes", "sha"}


def test_downscale_box_filter():
    px = np.zeros((4, 4, 4), np.uint8)
    px[..., 2] = 200  # red in BGRA
    rgb = downscale(px, long_side=2)
    assert rgb.shape == (2, 2, 3) and rgb[0, 0].tolist() == [200, 0, 0]
    assert encode_png(rgb)[:8] == b"\x89PNG\r\n\x1a\n"


# ---- validation -----------------------------------------------------------------------------

OBS = make_observation(SAFARI)
SEL = "instance:587F0C4C-A6D7-427E-A275-D640000A0400:95"


def act(**kw):
    base = {k: None for k in ACT_TOOL["input_schema"]["required"]}
    base.update(risky=False, reason="r")
    base.update(kw)
    return base


def test_validate_good_actions():
    a = validate(act(kind="click", element="16"), OBS)
    assert a == Action(kind="click", element=f"{SEL}#16", reason="r")
    # The executor's own form is accepted back from the model too.
    assert validate(act(kind="click", element=f"{SEL}#16"), OBS).element == f"{SEL}#16"
    a = validate(act(kind="click", target="the yellow star on the canvas"), OBS)
    assert a.target and a.element is None
    a = validate(act(kind="type", element="8", text="Ada"), OBS)
    assert a.text == "Ada"
    assert validate(act(kind="done", text="Finished."), OBS).kind == "done"
    assert validate(act(kind="scroll", element="3", dy=3), OBS).dy == 3


@pytest.mark.parametrize("data, msg", [
    (act(kind="click", element="999"), "not in the current accessibility tree"),
    (act(kind="click"), "exactly one of element or target"),
    (act(kind="click", element="16", target="x"), "exactly one"),
    (act(kind="fly"), "kind must be"),
    ({**act(kind="click", element="16"), "point": [1, 2]}, "unknown fields"),
    (act(kind="type", element="8"), "needs text"),
    (act(kind="type", element="8", text="Ada\n"), "one line"),
    (act(kind="drag", target="a"), "to_target"),
    (act(kind="wait", seconds=60), "seconds"),
    (act(kind="click", element=16), "must be a string"),
    (act(kind="click", element="16", risky="yes"), "risky"),
    ("click 16", "object"),
])
def test_validate_rejects(data, msg):
    with pytest.raises(InvalidAction, match=msg):
        validate(data, OBS)


# ---- planner with a scripted model ----------------------------------------------------------


class ScriptedModel:
    """Returns the scripted tool inputs in order; records what it was sent."""

    def __init__(self, *inputs, latency=100.0):
        self.inputs = list(inputs)
        self.sent = []
        self.latency = latency

    def __call__(self, system, tools, messages):
        self.sent.append((system, tools, [dict(m) for m in messages]))
        item = self.inputs.pop(0)
        if isinstance(item, Reply):
            return item
        n = len(self.sent)
        calls = [] if item is None else [(f"tu{n}", "act", item)]
        content = [{"type": "tool_use", "id": cid, "name": name, "input": inp} for cid, name, inp in calls]
        return Reply(content=content, tool_calls=calls, latency_ms=self.latency,
                     usage={"input_tokens": 1000, "output_tokens": 50})


def test_planner_valid_first_try_and_prompt_shape():
    m = ScriptedModel(act(kind="click", element="16"))
    d = Planner(m)("Pick Banana", OBS, [])
    assert d.action.element == f"{SEL}#16" and d.calls == 1 and d.errors == []
    system, tools, messages = m.sent[0]
    assert system[-1]["cache_control"] == {"type": "ephemeral"} and tools[0]["strict"] is True
    text = messages[0]["content"][-1]["text"]
    assert text.startswith("Task: Pick Banana") and "16 [ ] 开关按钮 Banana" in text


def test_planner_retries_once_with_tool_error_then_succeeds():
    m = ScriptedModel(act(kind="click", element="999"), act(kind="click", element="16"))
    d = Planner(m)("Pick Banana", OBS, [])
    assert d.action.element == f"{SEL}#16" and d.calls == 2 and len(d.errors) == 1
    retry_msgs = m.sent[1][2]
    assert [x["role"] for x in retry_msgs] == ["user", "assistant", "user"]
    err = retry_msgs[2]["content"][0]
    assert err["type"] == "tool_result" and err["is_error"] and err["tool_use_id"] == "tu1"
    assert d.usage["input_tokens"] == 2000


def test_planner_gives_up_after_second_invalid_reply():
    m = ScriptedModel({"kind": "click", "bogus": 1}, None)  # unknown field, then prose with no call
    d = Planner(m)("Pick Banana", OBS, [])
    assert d.action.kind == "ask" and d.calls == 2 and len(d.errors) == 2
    assert m.sent[1][2][-1]["content"][0]["type"] == "tool_result"
    # A reply with no tool call at all gets a plain-text nudge and is retried too.
    m = ScriptedModel(None, act(kind="done", text="ok"))
    assert Planner(m)("t", OBS, []).action.kind == "done"
    assert m.sent[1][2][-1]["content"].startswith("Invalid:")


def test_secret_entry_becomes_ask():
    m = ScriptedModel(act(kind="type", element="10", text="hunter2"))  # 10 = secure text field
    d = Planner(m)("Log in with my password hunter2", OBS, [])
    assert d.action.kind == "ask" and "hunter2" not in (d.action.text or "")


def test_refusal_becomes_ask():
    m = ScriptedModel(Reply(content=[], tool_calls=[], stop_reason="refusal"))
    assert Planner(m)("t", OBS, []).action.kind == "ask"


def test_history_rendered():
    m = ScriptedModel(act(kind="done", text="Done."))
    hist = [Step(Action(kind="click", target="the star"), "target not found (nothing found): 'the star'")]
    Planner(m)("t", OBS, hist)
    text = m.sent[0][2][0]["content"][-1]["text"]
    assert "1. click target 'the star' -> target not found" in text


# ---- step loop ------------------------------------------------------------------------------


class Screen:
    """A fake app: the tree shows a counter that the executor changes."""

    def __init__(self, frame=None):
        self.value = 0
        self.frame = frame

    def observe(self):
        raw = SAFARI.replace("submitted: no", f"submitted: no counter={self.value}")
        return make_observation(raw, self.frame, screenshot="never")


def test_loop_runs_to_done_and_writes_transcript(tmp_path):
    screen = Screen()
    executed = []

    def execute(a):
        executed.append(a)
        screen.value += 1
        return {"ok": True, "detail": "clicked"}

    m = ScriptedModel(act(kind="click", element="16"), act(kind="click", element="21", risky=True),
                      act(kind="done", text="Banana picked and submitted."))
    path = tmp_path / "t.jsonl"
    r = run_task("Pick Banana and submit", observe=screen.observe, plan=Planner(m), execute=execute,
                 transcript=path)
    assert r.status == "done" and r.text.startswith("Banana") and len(executed) == 2
    assert executed[1].risky
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert [x["event"] for x in lines] == ["start", "step", "step", "step", "end"]
    assert lines[1]["obs"]["tree_sha"] and "tree" not in lines[1]["obs"]
    assert lines[1]["plan"]["usage"]["input_tokens"] == 1000
    assert r.latencies_ms == [100.0, 100.0, 100.0]
    assert "2. click element 21 [risky] -> ok: clicked" in m.sent[2][2][0]["content"][-1]["text"]


def test_loop_step_limit():
    screen = Screen()

    def execute(a):
        screen.value += 1

    m = ScriptedModel(*[act(kind="click", element="16")] * 5)
    r = run_task("t", observe=screen.observe, plan=Planner(m), execute=execute, max_steps=3)
    assert r.status == "max_steps" and len(r.steps) == 3


def test_loop_stop_check_before_observe_and_before_execute():
    screen = Screen()
    m = ScriptedModel(act(kind="click", element="16"))
    r = run_task("t", observe=screen.observe, plan=Planner(m), execute=lambda a: None,
                 should_stop=lambda: True)
    assert r.status == "stopped" and m.sent == []

    calls = iter([False, True])  # passes before observing, trips before executing
    executed = []
    r = run_task("t", observe=screen.observe, plan=Planner(ScriptedModel(act(kind="click", element="16"))),
                 execute=executed.append, should_stop=lambda: next(calls))
    assert r.status == "stopped" and executed == []


def test_loop_epoch_style_stop():
    screen = Screen()
    ex = SimpleNamespace(epoch=0)

    def execute(a):
        screen.value += 1
        ex.epoch += 1  # e.g. the user pressed Esc during the action

    start = ex.epoch
    m = ScriptedModel(*[act(kind="click", element="16")] * 3)
    r = run_task("t", observe=screen.observe, plan=Planner(m), execute=execute,
                 should_stop=lambda: ex.epoch != start)
    assert r.status == "stopped" and len(r.steps) == 1


def test_repeat_without_change_becomes_ask():
    screen = Screen()  # execute changes nothing
    executed = []
    m = ScriptedModel(*[act(kind="click", element="16")] * 5)
    r = run_task("t", observe=screen.observe, plan=Planner(m), execute=executed.append)
    assert r.status == "ask" and len(executed) == 2 and "3 times" in r.text


def test_repeat_with_change_is_fine():
    screen = Screen()

    def execute(a):
        screen.value += 1

    m = ScriptedModel(*[act(kind="click", element="16")] * 4, act(kind="done", text="ok"))
    assert run_task("t", observe=screen.observe, plan=Planner(m), execute=execute).status == "done"


def test_executor_exception_is_a_failed_step():
    screen = Screen()

    def execute(a):
        screen.value += 1
        raise RuntimeError("driver busy")

    m = ScriptedModel(act(kind="click", element="16"), act(kind="done", text="ok"))
    r = run_task("t", observe=screen.observe, plan=Planner(m), execute=execute)
    assert r.steps[0].result == "failed: RuntimeError: driver busy" and r.status == "done"


def test_resolver_seam_found_and_not_found():
    screen = Screen(frame=FakeFrame())
    executed = []

    def execute(a):
        executed.append(a)
        screen.value += 1

    answers = iter([None, (41.0, 21.0, 0.9)])
    seen = []

    def resolve(pixels, desc):
        seen.append((pixels.shape, desc))
        return next(answers)

    m = ScriptedModel(act(kind="click", target="the yellow star"), act(kind="click", target="the yellow star"),
                      act(kind="done", text="ok"))
    r = run_task("star it", observe=screen.observe, plan=Planner(m), execute=execute, resolve=resolve)
    assert r.status == "done" and len(executed) == 1
    assert r.steps[0].result.startswith("target not found (nothing found)")
    assert executed[0].point == (100 + 40.5 / 2, 50 + 20.5 / 2) and executed[0].resolved()
    assert seen[0] == ((300, 500, 4), "the yellow star")
    # The planner was told on the next step.
    assert "target not found" in m.sent[1][2][0]["content"][-1]["text"]


def test_resolver_low_confidence_is_not_found():
    screen = Screen(frame=FakeFrame())
    m = ScriptedModel(act(kind="click", target="x"), act(kind="ask", text="Where is it?"))
    r = run_task("t", observe=screen.observe, plan=Planner(m), execute=lambda a: None,
                 resolve=lambda p, d: SimpleNamespace(x=1, y=1, confidence=0.05), min_confidence=0.3)
    assert r.status == "ask" and "confidence 0.05" in r.steps[0].result


# ---- label and number must name the same element (Calculator runs 7 and 10 of calc-restart-20261215T230839) ----

KEYS = make_observation(
    "Window 0: \"计算器\", App: \"计算器\"\n0 standard window 计算器, Actions: AXRaise\n"
    "\t\t\tRegion: 3 滚动区 编辑字段\n\t\t\t\t4 text ‎0\n"
    "\t\t\t5 button 删除 | 6 button 全部清除 | 7 button 百分比 | 8 button 除\n"
    "\t\t\t9 button 7 | 10 button 8 | 11 button 9     | 12 button 乘\n"
    "\t\t\t17 button 1 | 18 button 2 | 19 button 3     | 20 button 加\n")


def test_a_label_taken_for_a_number_is_rejected_with_what_the_tree_shows():
    # The planner wanted the key 7 (element 9) and wrote 11, which is the key 9.
    with pytest.raises(InvalidAction, match=r"element 11 is 'button 9' in the tree, not '7'"):
        validate(act(kind="click", label="7", element="11"), KEYS)
    with pytest.raises(InvalidAction, match="element 20 is 'button 加'"):
        validate(act(kind="click", label="button 2", element="20"), KEYS)


def test_matching_labels_pass_in_the_forms_a_model_writes():
    for label, element in (("7", "9"), ("button 7", "9"), ("Button 9", "11"), ("乘", "12"), ("0", "4"),
                           ("编辑字段", "3"), ("standard window 计算器", "0"), (None, "9"),
                           ("按钮 全部清除", "6")):  # the role word in the app's language: live run 1 of 20261215T232252
        assert validate(act(kind="click", label=label, element=element), KEYS).element == element
    assert validate(act(kind="click", label="Banana", element="16"), OBS).element == f"{SEL}#16"


def test_plan_step_with_a_wrong_number_is_sent_back_once():
    from openskydive.planner.plan import PLAN_TOOL, PlanPlanner

    assert list(PLAN_TOOL["input_schema"]["properties"]["steps"]["items"]["properties"])[:3] == ["kind", "label", "element"]

    def step(label, element):
        return {**act(kind="click", label=label, element=element), "expect": {"kind": "none", "text": None},
                "stream": "none", "also": [], "until": None, "count": None}

    replies = iter([[step("乘", "12"), step("7", "11")], [step("乘", "12"), step("7", "9")]])
    seen = []

    def model(system, tools, messages):
        seen.append(messages)
        return Reply(content=[], tool_calls=[("id1", "plan", {"steps": next(replies)})], latency_ms=1.0)

    d = PlanPlanner(model)("t", KEYS, [])
    assert d.calls == 2 and [s.action.element for s in d.steps] == ["12", "9"]
    assert "step 2: element 11 is 'button 9' in the tree, not '7'" in d.errors[0]
    assert "element 11 is 'button 9'" in seen[1][-1]["content"][0]["content"]
