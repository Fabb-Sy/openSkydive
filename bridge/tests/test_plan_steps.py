"""run_plan's steps: what is accepted, how each is checked against the tree, and the code it runs."""

import ast

import pytest

from openskydive_bridge.gate import is_input
from openskydive_bridge.plan_steps import (
    InvalidStep,
    labels_match,
    names_elements,
    read_plan,
    risky_chord,
    step_code,
    tree_elements,
)
from openskydive_bridge.scope import EveryApp, OneApp

CALC = """Window 1: "计算器", App: "计算器"; computer.app('instance:58:93').read(window=1).
Tree: full
AX: collected; Image: not requested.
82 standard window 计算器, Secondary Actions: 提高
	Region: 87 滚动区 编辑字段
		88 text "42"
	Elements [button]:
		89 删除 | 90 全部清除 | 91 百分比 | 92 除
			89:
				Help: 删除输入的上个数字或操作（长按全部删除）
		93 7 | 94 8 | 95 9 | 96 乘
		105 更改正负号 | 106 0 | 107 点 | 108 等于
"""

FORM = """Window 0, App: "Safari"; computer.app('instance:58:95').read(window=0).
Tree: full
0 standard window Planner test page
			Field: 7 text Name, Labels for: 8
				8 文本栏 (text-input) Name, Placeholder: Your name, Value: "", Secondary Actions: 按下
				10 安全文本栏 (text-input) Password, Protected: true, Value: "", Secondary Actions: 按下
				14 [ ] 开关按钮 Apple, Minimum: 0, Maximum: 0 [13 container Position: left, Value: ""]
				21 button Submit, Value: ""
"""


def step(**fields):
    return {"kind": "click", "title": "Press", "expect": {"kind": "none"}, **fields}


def plan(*steps, **extra):
    return {"app": "Calculator", "steps": list(steps), **extra}


def test_the_tree_numbers_are_read_off_every_line_shape():
    assert {88, 89, 90, 93, 96, 105, 108} <= tree_elements(CALC)
    assert {7, 8, 10, 14, 21} <= tree_elements(FORM)


def test_an_element_needs_its_label_and_they_must_name_the_same_control():
    assert read_plan(plan(step(element=93, label="7")), CALC).steps[0].element == 93
    with pytest.raises(InvalidStep, match="label"):
        read_plan(plan(step(element=93)), CALC)
    # The digits of a key taken for its element number: "7" is element 93, not 7.
    with pytest.raises(InvalidStep, match="is '8' in the tree"):
        read_plan(plan(step(element=94, label="7")), CALC)
    with pytest.raises(InvalidStep, match="not in the app's tree"):
        read_plan(plan(step(element=999, label="7")), CALC)


def test_labels_ignore_the_trees_states_attributes_and_translated_roles():
    assert labels_match("textfield Name", "文本栏 (text-input) Name, Placeholder: Your name")
    assert labels_match("button Submit", "button (collapsed) Submit, Actions: AXShowMenu")
    assert labels_match("text field", "文本栏 (text-input) Name")
    assert not labels_match("1", "button 12")
    assert not labels_match("button", "文本栏 (text-input) Name")


def test_an_invalid_step_cuts_the_plan_there():
    read = read_plan(plan(step(element=93, label="7"), step(element=94, label="7"), step(element=95, label="9")), CALC)
    assert [s.element for s in read.steps] == [93]
    assert read.cut.startswith("step 2 was invalid")
    with pytest.raises(InvalidStep, match="step 1 was invalid"):
        read_plan(plan(step(element=94, label="7")), CALC)


def test_done_is_dropped_when_the_plan_was_cut():
    read = read_plan(plan(step(element=93, label="7"), step(element=999, label="x"), done=True), CALC)
    assert not read.done


def test_a_toggle_click_must_be_checked_by_its_new_state():
    app = {"app": "Safari", "steps": [step(element=14, label="Apple")]}
    with pytest.raises(InvalidStep, match="tree_text"):
        read_plan(app, FORM)
    app["steps"][0]["expect"] = {"kind": "tree_text", "text": "[x] 开关按钮 Apple"}
    assert read_plan(app, FORM).steps[0].element == 14


def test_typing_into_a_password_field_needs_the_users_yes():
    typed = read_plan({"app": "Safari", "steps": [
        {"kind": "type", "title": "Type the password", "element": 10, "label": "Password", "text": "x",
         "expect": {"kind": "none"}},
        {"kind": "type", "title": "Type the name", "element": 8, "label": "Name", "text": "Ada",
         "expect": {"kind": "none"}},
    ]}, FORM)
    assert typed.steps[0].risk() == "marked risky"
    assert typed.steps[1].risk() is None


def test_chords_that_are_hard_to_undo_are_risky_on_every_desktop():
    assert risky_chord("Cmd+Q") and risky_chord("cmd+Return") and risky_chord("alt+F4") and risky_chord("ctrl+w")
    assert risky_chord("cmd+a") is None and risky_chord("return") is None and risky_chord("nonsense+") is None
    key = read_plan(plan({"kind": "key", "title": "Quit", "text": "cmd+q", "expect": {"kind": "none"}}), None)
    assert key.steps[0].risk().startswith("key super+q")


@pytest.mark.parametrize("fields, message", [
    ({"kind": "click"}, "exactly one of element or at"),
    ({"kind": "click", "element": 93, "label": "7", "at": [1, 2]}, "exactly one of element or at"),
    ({"kind": "type"}, "type needs text"),
    ({"kind": "type", "text": "a\nb"}, "one line"),
    ({"kind": "type", "text": "a", "at": [1, 2]}, "not to a point"),
    ({"kind": "key", "text": "a", "at": [1, 2]}, "takes no at"),
    ({"kind": "scroll", "at": [1, 2]}, "direction"),
    ({"kind": "wait", "seconds": 30}, "seconds"),
    ({"kind": "click", "at": [-1, 2]}, "inside the screenshot"),
    ({"kind": "click", "at": [1, 2], "expect": {"kind": "tree_text"}}, "tree_text needs text"),
    ({"kind": "click", "at": [1, 2], "expect": {"kind": "region_change"}}, "expect.kind"),
    ({"kind": "drag", "at": [1, 2]}, "kind must be"),
    ({"kind": "click", "at": [1, 2], "code": "x"}, "unknown fields"),
])
def test_a_step_that_cannot_run_as_written_is_refused(fields, message):
    with pytest.raises(InvalidStep, match=message):
        read_plan(plan(step(**fields)), None)


def test_a_plan_needs_an_app_and_one_to_twelve_steps():
    for bad in ({"steps": [step(at=[1, 2])]}, plan(), plan(*[step(at=[1, 2])] * 13), "not json", ["x"]):
        with pytest.raises(InvalidStep):
            read_plan(bad, None)
    assert read_plan('{"app": "Calculator", "steps": [{"kind": "key", "title": "k", "text": "a", '
                     '"expect": {"kind": "none"}}]}', None).app == "Calculator"


def test_names_elements_says_when_the_tree_is_needed():
    assert names_elements(plan(step(element=93, label="7")))
    assert not names_elements(plan(step(at=[1, 2])))


ALL_KINDS = [
    step(element=93, label="7"),
    step(at=[10, 20.5]),
    {"kind": "double_click", "title": "Open", "element": 93, "label": "7", "expect": {"kind": "none"}},
    {"kind": "double_click", "title": "Open", "at": [3, 4], "expect": {"kind": "none"}},
    {"kind": "type", "title": "Name", "element": 8, "label": "Name", "text": 'Ada "Lovelace" é', "expect": {"kind": "none"}},
    {"kind": "type", "title": "Into the focus", "text": "x", "expect": {"kind": "none"}},
    {"kind": "key", "title": "Select all", "text": "cmd+a", "expect": {"kind": "none"}},
    {"kind": "key", "title": "Tab", "element": 8, "label": "Name", "text": "tab", "expect": {"kind": "none"}},
    {"kind": "scroll", "title": "Down", "at": [5, 6], "direction": "down", "pages": 2, "expect": {"kind": "none"}},
    {"kind": "scroll", "title": "Down", "element": 8, "label": "Name", "direction": "up", "expect": {"kind": "none"}},
]


@pytest.mark.parametrize("app", ["Calculator", 'Odd "name"', "计算器"])
def test_every_step_reaches_the_app_only_through_its_object_input(app):
    for raw in ALL_KINDS:
        read = read_plan({"app": app, "steps": [raw]}, None)
        code = step_code(read.app, read.steps[0])
        ast.parse(code)
        assert is_input(code), code
        # Never the desktop-wide input that moves the pointer, types into the focus or takes the foreground.
        assert not code.startswith("computer.") or code.startswith("computer.app("), code
        assert "computer.click" not in code and "computer.type_text" not in code and "computer.press_key" not in code
        assert EveryApp().refusal(code) is None
        assert OneApp(app).refusal(code) is None, code
        assert OneApp("Another app").refusal(code) is not None


def test_the_code_says_what_the_step_does():
    read = read_plan({"app": "Calculator", "steps": ALL_KINDS[:2]}, None)
    assert step_code("Calculator", read.steps[0]) == 'computer.app("Calculator").element(93).click()'
    assert step_code("Calculator", read.steps[1]) == 'computer.app("Calculator").click(at=(10, 20.5))'
    wait = read_plan(plan({"kind": "wait", "title": "Wait", "seconds": 1, "expect": {"kind": "none"}}), None)
    assert step_code("Calculator", wait.steps[0]) is None
