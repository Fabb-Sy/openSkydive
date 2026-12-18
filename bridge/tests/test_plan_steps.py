"""run_plan's steps: what is accepted, how each is checked against the tree, and the code it runs."""

import ast

import pytest

from openskydive_bridge.gate import Decision, Gate, is_input, takes_over_input
from openskydive_bridge.plan_steps import (
    InvalidStep,
    element_label,
    element_line,
    is_secret_field,
    labels_match,
    names_elements,
    read_plan,
    risky_chord,
    step_code,
    none_on_screen,
    on_screen_code,
    reported_focus,
    surprise,
    tree_elements,
    unusable,
    window_state,
)
from openskydive_bridge.scope import EveryApp, OneApp

from .driver_fixtures import CHROME_FORM, calculator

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
    assert risky_chord("cmd+a") is None and risky_chord("return") is None
    assert risky_chord("nonsense+")  # a chord it cannot read is asked about (review 1, item 7)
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
    ({"kind": "click", "at": [1, 2], "expect": {"kind": "pixel_change"}}, "expect.kind"),
    ({"kind": "key", "text": "a", "expect": {"kind": "region_change"}}, "only a click"),
    ({"kind": "click", "element": 3, "label": "7", "expect": {"kind": "region_change"}}, "only a click"),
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



# ---- the app's window, as the driver at 8f79c0b wrote it on a real desktop (macOS, 2026-12-16) ----
# Window structure only: TextEdit with a new blank document, its Save sheet open, then minimized; the
# instance id is replaced. "Blocked by:" and "Detailed observation:" are from the driver's source only.

TITLED = 'Window 1: "未命名", App: "文本编辑"; computer.app(\'instance:B:109\').read(window=1).\nTree: diff\n'
UNTITLED = 'Window 0, App: "文本编辑"; computer.app(\'instance:B:109\').read(window=0).\nTree: full\n'
SHEET = ('App: "文本编辑".\nWindow 0: "未命名" (not expanded); window=0\nTree: diff\n'
         'Window 1: "" (current, reports input, modal, parent=0); window=1\nAX: collected; Image: not requested.\n')
MINIMIZED = 'App: "文本编辑".\nReported input window: unknown\nTree: diff\nAX: collected; Image: not requested.\n'
LISTED = "app=0 window=1 '保存' (background app)\napp=0 window=0 '未命名' (background app)"
NONE_LISTED = "No visible windows observed for 'TextEdit'."


def test_one_window_read_is_the_target_with_or_without_its_title():
    assert window_state(TITLED + "\t5 button Save\n") == window_state(TITLED)
    assert window_state(TITLED).target == "1" and window_state(UNTITLED).target == "0"
    state = window_state(TITLED)
    assert state.blocked_by is None and state.modal_for is None and unusable(state) is None


def test_an_open_sheet_is_the_current_window_and_modal_for_the_one_below():
    state = window_state(SHEET)
    assert state.target == "1" and state.modal_for == "0" and state.blocked_by is None
    # Steps written for the sheet go to it; only a change of window between reads stops a plan.
    assert unusable(state) is None


def test_a_minimized_window_is_not_in_the_tree():
    assert window_state(MINIMIZED).target is None


def test_a_detailed_observation_names_the_current_window():
    tree = UNTITLED.replace("Tree: full", "Detailed observation: Window 3; window=3\nTree: full")
    assert window_state(tree).target == "3"


def test_blocked_by_goes_to_the_window_whose_part_it_is_in():
    state = window_state(UNTITLED + "Blocked by: 2\n\t5 button Save\n")
    assert state.blocked_by == "2" and "blocked by window 2 of the same app" in unusable(state)
    several = SHEET.replace("(current, reports input, modal, parent=0)", "(modal, parent=0)") + \
        'Window 3: "未命名 2" (current); window=3\n\nBlocked by: 4\n'
    assert window_state(several).target == "3" and window_state(several).blocked_by == "4"
    other = SHEET + 'Window 5: "Tape"; window=5\n\nBlocked by: 6\n'
    assert window_state(other).target == "1" and window_state(other).blocked_by is None


def test_several_windows_with_no_current_and_text_not_recognised_are_unknown():
    assert window_state(SHEET.replace("current, ", "")).target is None
    for tree in ("", "Something else\n", "Tree: full\n"):
        state = window_state(tree)
        assert state.target is None and unusable(state) is None


def test_surprise_names_a_sheet_a_block_and_a_new_window_but_not_a_new_title():
    before = window_state(UNTITLED)
    assert surprise(before, window_state(SHEET)) == \
        "a dialog or sheet (window 1) opened and is now the app's current window"
    assert surprise(window_state(TITLED), window_state(TITLED.replace('"未命名"', '"Note.txt"'))) is None
    assert surprise(before, window_state(UNTITLED + "Blocked by: 2\n")) == \
        "a dialog or sheet (window 2) now blocks the app's window"
    assert "window 0 -> 1" in surprise(before, window_state(TITLED))
    assert surprise(before, window_state(MINIMIZED)) is None  # unknown: the listing tells
    assert surprise(before, before) is None


def test_only_an_empty_listing_with_nothing_held_back_means_none_on_screen():
    assert on_screen_code("TextEdit") == 'print(computer.list_windows(app_name="TextEdit"))'
    assert none_on_screen(NONE_LISTED)
    assert not none_on_screen(LISTED)
    assert not none_on_screen(NONE_LISTED + "\nWindowServer catalogue unavailable")
    assert not none_on_screen("")


def focus_after(click_expect: dict, focus: dict) -> dict:
    click = {"kind": "click", "title": "Open the field", "element": 5, "label": "Name", "expect": click_expect}
    return {"app": "Notes", "steps": [click, focus]}


def test_typing_to_the_focus_right_after_an_unchecked_click_is_cut():
    plan = read_plan(focus_after({"kind": "none"}, {"kind": "type", "title": "Type", "text": "hi",
                                                    "expect": {"kind": "none"}}), None)
    assert len(plan.steps) == 1 and "give that step an expect" in plan.cut
    plan = read_plan(focus_after({"kind": "none"}, {"kind": "key", "title": "Enter", "text": "tab",
                                                    "expect": {"kind": "tree_text", "text": "x"}}), None)
    assert len(plan.steps) == 1


def test_typing_after_a_checked_click_or_into_an_element_or_keys_in_a_row_stay():
    checked = {"kind": "tree_text", "text": "focused"}
    assert len(read_plan(focus_after(checked, {"kind": "type", "title": "Type", "text": "hi",
                                               "expect": {"kind": "none"}}), None).steps) == 2
    into = {"kind": "type", "title": "Type", "text": "hi", "element": 5, "label": "Name", "expect": {"kind": "none"}}
    assert len(read_plan(focus_after({"kind": "none"}, into), None).steps) == 2
    keys = [{"kind": "key", "title": f"Press {d}", "text": d, "expect": {"kind": "none"}} for d in "789"]
    assert len(read_plan({"app": "Calculator", "steps": keys}, None).steps) == 3


# ---- what the bridge's gate makes of a plan's steps ----

EVERY_KIND = [
    {"kind": "click", "title": "Press 7", "element": 9, "label": "7", "expect": {"kind": "none"}},
    {"kind": "click", "title": "Click the spot", "at": [10, 20], "expect": {"kind": "none"}},
    {"kind": "double_click", "title": "Open it", "element": 9, "label": "7", "expect": {"kind": "none"}},
    {"kind": "type", "title": "Type the name", "text": "Ann", "expect": {"kind": "none"}},
    {"kind": "type", "title": "Type the name", "element": 9, "label": "7", "text": "Ann", "expect": {"kind": "none"}},
    {"kind": "key", "title": "Press Return", "text": "return", "expect": {"kind": "none"}},
    {"kind": "scroll", "title": "Scroll down", "direction": "down", "at": [10, 20], "expect": {"kind": "none"}},
]


def one_step(data: dict):
    return read_plan({"app": "Calculator", "steps": [data]}, None).steps[0]


def test_no_step_takes_over_the_mouse_and_keyboard():
    for data in EVERY_KIND:
        code = step_code("Calculator", one_step(data))
        assert not takes_over_input(code), code


def test_the_gate_asks_about_a_step_marked_risky_and_only_then():
    code = step_code("Calculator", one_step(EVERY_KIND[0]))
    gate = Gate("act", EveryApp())
    assert gate.check("Press 7", code) is Decision.ALLOW
    assert gate.check("Press 7", code, risky=True) is Decision.CONFIRM
    assert Gate("act", EveryApp(), confirm=False).check("Press 7", code, risky=True) is Decision.ALLOW
    assert Gate("act", EveryApp(), confirm_all=True).check("Press 7", code) is Decision.CONFIRM
    assert Gate("dry", EveryApp()).check("Press 7", code, risky=True) is Decision.REFUSE
    assert Gate("act", EveryApp()).check("Look", "computer.app('X').read()", risky=True) is Decision.ALLOW


# ---- review 1, items 4, 6 and 7 -----------------------------------------------------------------------

def _plan_of(*steps):
    return read_plan({"app": "Calculator", "steps": list(steps)}, None)


_CLICK = {"kind": "click", "title": "Open", "element": 5, "label": "Open", "expect": {"kind": "none"}}
_RETURN = {"kind": "key", "title": "Confirm", "text": "return", "expect": {"kind": "none"}}


@pytest.mark.parametrize("between", [
    {"kind": "wait", "title": "Wait", "seconds": 0.1, "expect": {"kind": "none"}},
    {"kind": "scroll", "title": "Scroll", "element": 6, "label": "list", "direction": "down", "expect": {"kind": "none"}},
    {"kind": "type", "title": "Type", "element": 7, "label": "Name", "text": "a", "expect": {"kind": "none"}},
])
def test_a_focus_step_is_cut_after_an_unchecked_click_with_steps_between(between):
    """(4) Since the last checked read, a click may have opened a dialog; a wait or a scroll does not undo that."""
    plan = _plan_of(_CLICK, between, _RETURN)
    assert len(plan.steps) == 2 and "step 3 was invalid" in plan.cut


def test_a_focus_step_after_an_unchecked_key_is_cut_too():
    """(4) A key such as cmd+o opens a window as a click does."""
    plan = _plan_of({**_RETURN, "text": "cmd+o", "title": "Open"}, _RETURN)
    assert len(plan.steps) == 1 and "step 2 was invalid" in plan.cut


def test_a_tree_text_check_confirms_the_focus_again():
    checked = {**_CLICK, "expect": {"kind": "tree_text", "text": "Name"}}
    plan = _plan_of(_CLICK, checked, _RETURN)
    assert len(plan.steps) == 3 and not plan.cut


def test_an_element_number_inside_text_is_not_that_element():
    """(6) "Total: 5 items" is element 12's text, not element 5."""
    tree = "Tree: full\n\t12 text Total: 5 items\n\t5 secure text field Password\n"
    assert is_secret_field(tree, 5)
    assert element_label(tree, 5) == "secure text field Password"
    tree = "Tree: full\n\t12 text Total: 5 items\n"
    assert element_line(tree, 5) == "" and 5 not in tree_elements(tree)


def test_element_lines_with_a_heading_or_after_a_bar_are_found():
    tree = "Tree: full\n\tRegion: 1 分离组\n\t\t9 button 7 | 10 button 8\n\tElements [标尺标记]: 38 Value: 0 | 39 Value: 2\n"
    assert element_label(tree, 1) == "分离组" and element_label(tree, 10) == "button 8"
    assert {1, 9, 10, 38, 39} <= tree_elements(tree)


@pytest.mark.parametrize("chord", ["super+shift+w", "ctrl+shift+w", "ctrl+F4", "alt+shift+F4", "super+alt+q",
                                   "ctrl+shift+q", "super+d", "super+shift+Delete", "super+shift+Return", "cmd+s",
                                   "cmd+n", "ctrl+alt+t"])
def test_a_chord_not_known_to_be_safe_is_asked_about(chord):
    """(7) Not a list of the dangerous ones: any chord with a modifier outside a small safe list."""
    assert risky_chord(chord) is not None


@pytest.mark.parametrize("chord", ["cmd+a", "cmd+c", "cmd+v", "cmd+x", "cmd+z", "cmd+shift+z", "ctrl+a",
                                   "shift+tab", "shift+left", "alt+left", "cmd+left", "return", "escape", "tab",
                                   "a", "delete", "f5"])
def test_a_safe_chord_or_a_plain_key_is_not(chord):
    assert risky_chord(chord) is None


def test_typed_text_is_typed_as_given():
    """(review 1, item 14) Leading and trailing spaces are part of what is typed; a single space too."""
    plan = _plan_of({"kind": "type", "title": "Space", "element": 5, "label": "Name", "text": " ",
                     "expect": {"kind": "none"}},
                    {"kind": "type", "title": "Pad", "element": 5, "label": "Name", "text": "  a b ",
                     "expect": {"kind": "none"}})
    assert [step.text for step in plan.steps] == [" ", "  a b "]


# ---- the real form tree (review 2, item 3) ------------------------------------------------------------

def test_only_the_field_itself_says_whether_it_is_a_password_field():
    """Name (14), its label (13) and the password's label (16) share the password field's line."""
    assert [is_secret_field(CHROME_FORM, n) for n in (13, 14, 16, 17)] == [False, False, False, True]


def test_the_focus_the_driver_reported_is_read():
    assert reported_focus(CHROME_FORM) == 8 and reported_focus(calculator()) == 31
    assert reported_focus("Tree: full\n0 standard window\n") is None


def test_a_window_line_with_no_title_still_says_which_window_is_current():
    """(review 2, item 4) Chrome's window is written `Window 0: (main, current, reports input); window=0`."""
    assert window_state(CHROME_FORM).target == "0"
    assert window_state('App: "X".\nWindow 0: "Doc (draft)" (main); window=0\n'
                        'Window 1: (current, modal, parent=0); window=1\nTree: full\n').modal_for == "0"


def test_ctrl_c_and_ctrl_z_are_asked_about_cmd_c_and_cmd_z_are_not():
    """(review 2, item 5) In a terminal ctrl+c interrupts and ctrl+z suspends."""
    assert risky_chord("ctrl+c") and risky_chord("ctrl+z")
    assert risky_chord("cmd+c") is None and risky_chord("cmd+z") is None


def test_a_printable_character_and_its_shift_form_are_typing_not_unreadable_chords():
    """(review 2, item 5) Calculator's keyboard: `+`, `*`, `shift+8`, `shift+=`."""
    for key in ("+", "*", "=", "shift+8", "shift+=", "Shift+A"):
        assert risky_chord(key) is None, key
    assert risky_chord("shift+f4") is not None and risky_chord("cmd+") is not None


def test_a_window_title_with_a_semicolon_is_read():
    """(review 3, item 3) A title may hold a semicolon; a window with no title is still read."""
    assert window_state('App: "X".\nWindow 0: "a; b" (main, current); window=0\nTree: full\n').target == "0"
    assert window_state(CHROME_FORM).target == "0"


def test_the_prompt_says_how_to_check_a_typed_sum_and_to_end_with_done():
    from openskydive_bridge.plan_steps import PROMPT_SECTION

    text = " ".join(PROMPT_SECTION.split())
    assert "display often shows the whole entry (`text 12×7`)" in text
    assert "check the result on the last one (`text 84` after =)" in text
    assert "always set `done: true` and a `summary`" in text
    assert "cmd's copy, cut, paste, undo, redo, select all and find" in text


def test_the_prompt_offers_run_plan_from_a_screenshot_too():
    """(qa/demo 12-18) On pages drawn in a canvas there is no tree, and the model never chose run_plan while
    its section began 'Once you have read an app's tree'; it batched the same clicks in computer_use code."""
    from openskydive_bridge.plan_steps import PROMPT_SECTION, TOOL_DESCRIPTION

    text = " ".join(PROMPT_SECTION.split())
    assert "Once you have read an app's tree or its screenshot" in text
    assert "rather than one computer_use call per step or the same steps batched in one computer_use code block" in text
    assert "place the steps with `at` and check them with `region_change`" in text
    assert TOOL_DESCRIPTION.startswith("Use this instead of a computer_use code block")
    assert "latest screenshot (`at` points)" in TOOL_DESCRIPTION


def test_a_type_step_types_at_most_max_type_chars_and_says_to_split_longer_text():
    """(review of #159, N2) A step that sends input is cut at 15 s, and a cut type step has typed only part of its
    text: longer text is refused before anything runs, with how to send it."""
    from openskydive_bridge.plan_steps import MAX_TYPE_CHARS

    def typing(text):
        return {"kind": "type", "title": "Notes", "element": 5, "label": "Name", "text": text, "expect": {"kind": "none"}}

    assert _plan_of(typing("a" * MAX_TYPE_CHARS)).steps[0].text == "a" * MAX_TYPE_CHARS
    with pytest.raises(InvalidStep, match=f"{MAX_TYPE_CHARS + 1} characters.*split it into several type steps"):
        _plan_of(typing("a" * (MAX_TYPE_CHARS + 1)))


def test_a_plan_with_a_type_step_too_long_anywhere_runs_none_of_its_steps():
    """(review of #163, 1) The text's length does not depend on the screen, so a type step too long anywhere in the
    plan refuses the whole plan: the valid steps before it do not type half of what the model meant."""
    from openskydive_bridge.plan_steps import MAX_TYPE_CHARS

    hello = {"kind": "type", "title": "a", "text": "Hello ", "expect": {"kind": "none"}}
    long = {"kind": "type", "title": "b", "text": "x" * (MAX_TYPE_CHARS + 1), "expect": {"kind": "none"}}
    with pytest.raises(InvalidStep, match=r"^step 2 types 201 characters.*split it.*nothing was run$"):
        _plan_of(hello, long)
    with pytest.raises(InvalidStep, match="step 3 types"):
        _plan_of(_CLICK, hello, long)


def test_the_type_limit_counts_utf16_units_so_an_emoji_counts_twice():
    """(review of #163, 4) A driver that sends one key event per UTF-16 unit types an emoji as two: the limit counts
    those units, so text of emoji stays as quick to type as the same number of plain characters."""
    from openskydive_bridge.plan_steps import MAX_TYPE_CHARS, type_length

    assert type_length("a中é") == 3 and type_length("😀") == 2
    half = "😀" * (MAX_TYPE_CHARS // 2)
    assert _plan_of({"kind": "type", "title": "a", "text": half, "expect": {"kind": "none"}}).steps[0].text == half
    with pytest.raises(InvalidStep, match=f"{MAX_TYPE_CHARS + 2} characters"):
        _plan_of({"kind": "type", "title": "a", "text": half + "😀", "expect": {"kind": "none"}})


def test_a_type_step_with_a_lone_surrogate_is_refused_as_invalid_not_a_codec_error():
    """(review of #163, after 160094a) JSON "\\ud800" decodes to half of a UTF-16 pair: counting it raised
    UnicodeEncodeError, which run_plan does not catch, so the model saw only a codec message. It is an invalid
    step now, and, like a step too long, it refuses the whole plan."""
    import json

    from openskydive_bridge.plan_steps import read_step, type_length

    lone = json.loads('"a\\ud800b"')
    assert type_length(lone) == 3
    hello = {"kind": "type", "title": "a", "text": "Hello ", "expect": {"kind": "none"}}
    bad = {"kind": "type", "title": "b", "text": lone, "expect": {"kind": "none"}}
    with pytest.raises(InvalidStep, match=r"^step 2: type text holds a lone UTF-16 surrogate.*nothing was run$"):
        _plan_of(hello, bad)
    with pytest.raises(InvalidStep, match="lone UTF-16 surrogate"):
        read_step(bad, None)
    assert _plan_of({**bad, "text": json.loads('"\\ud83d\\ude00"')}).steps[0].text == "😀"  # a whole pair is fine
