import pytest

from openskydive_bridge.gate import (
    points_globally,
    continues_drag,
    drags_held,
    points_at_screen,
    aims_its_keys,
    keys_to_front,
    Decision,
    Gate,
    OutOfScope,
    is_input,
    needs_confirmation,
    presses_keys,
    risky_element,
    risky_words,
    takes_over_input,
    used_global_input,
)
from openskydive_bridge.scope import EveryApp, OneApp


@pytest.mark.parametrize(
    "title",
    ["Send the reply", "Sending email to Mara", "Delete the file", "Empty the Trash", "Pay the invoice",
     "Confirm purchase", "Submit the order", "Enter the password", "Type the passcode"],
)
def test_risky_titles_need_confirmation(title):
    assert needs_confirmation(title, "app.element(3).click()")


@pytest.mark.parametrize("title", ["Clicking Export", "Reading the window", "Open the Sent folder", "Scroll down"])
def test_ordinary_titles_do_not(title):
    assert not needs_confirmation(title, "app.element(3).click()")


def test_a_read_only_call_never_needs_confirmation_whatever_its_title():
    assert not needs_confirmation("Check whether Send is enabled", "app.read()")


@pytest.mark.parametrize(
    "code",
    ["app.element(3).click()", "app.type_text('hi')", "computer.press_key('return')", "e.perform_action('press')",
     "app.scroll(0, -3)", "app.paste('x')", "app.drag(a, b)"],
)
def test_calls_that_send_input_are_recognised(code):
    assert is_input(code)


@pytest.mark.parametrize("code", ["app.read()", "computer.list_apps()", "app.read(view='both')", "print(1)"])
def test_calls_that_only_look_are_not_input(code):
    assert not is_input(code)


def test_act_mode_allows_ordinary_input():
    assert Gate("act", EveryApp()).check("Clicking Export", "app.element(3).click()") == Decision.ALLOW


def test_act_mode_asks_before_a_risky_action():
    assert Gate("act", EveryApp()).check("Send the reply", "app.element(3).click()") == Decision.CONFIRM


def test_act_mode_does_not_ask_when_confirmations_are_off():
    assert Gate("act", EveryApp(), confirm=False).check("Send the reply", "app.element(3).click()") == Decision.ALLOW


@pytest.mark.parametrize("mode", ["dry", "guide"])
def test_dry_run_and_guide_refuse_input(mode):
    assert Gate(mode, EveryApp()).check("Clicking Export", "app.element(3).click()") == Decision.REFUSE


@pytest.mark.parametrize("mode", ["dry", "guide"])
def test_dry_run_and_guide_still_let_the_agent_look(mode):
    assert Gate(mode, EveryApp()).check("Reading the window", "app.read()") == Decision.ALLOW


def test_an_unknown_mode_is_an_error():
    with pytest.raises(ValueError):
        Gate("fly", EveryApp())


def test_a_risky_word_in_the_code_asks_even_when_the_title_is_bland():
    assert needs_confirmation("Clicking the button", "app.element('Send').click()")


def test_confirm_all_asks_before_every_input_step_whatever_its_title():
    gate = Gate("act", EveryApp(), confirm_all=True)
    assert gate.check("Click the blue button", "app.element(42).click()") == Decision.CONFIRM
    assert gate.check("Type the name", "app.type_text('Mara')") == Decision.CONFIRM


def test_confirm_all_still_lets_a_look_run_without_asking():
    assert Gate("act", EveryApp(), confirm_all=True).check("Reading the window", "app.read()") == Decision.ALLOW


@pytest.mark.parametrize("mode", ["dry", "guide"])
def test_confirm_all_does_not_make_dry_run_or_guide_act(mode):
    assert Gate(mode, EveryApp(), confirm_all=True).check("Click OK", "app.element(1).click()") == Decision.REFUSE


@pytest.mark.parametrize(
    "code", ["computer.press_key('escape')", "app.press_key ('return')", "a.read(); b.press_key('tab')"]
)
def test_steps_that_press_keys_are_recognised(code):
    assert presses_keys(code)


@pytest.mark.parametrize("code", ["app.element(3).click()", "app.type_text('press_key')", "app.read()"])
def test_other_steps_do_not_press_keys(code):
    assert not presses_keys(code)


@pytest.mark.parametrize("mode", ["act", "dry", "guide"])
def test_private_mode_keeps_even_a_read_outside_the_shared_app_from_running(mode):
    gate = Gate(mode, OneApp("Mail"))
    assert gate.check("Look at the screen", "computer.read()") == OutOfScope(OneApp("Mail").refusal("computer.read()"))
    assert gate.check("Read Mail", 'computer.app("Mail").read()') == Decision.ALLOW


def test_private_mode_still_asks_before_a_risky_step_in_the_shared_app():
    assert Gate("act", OneApp("Mail")).check("Send the reply", 'computer.app("Mail").element(5).click()') == Decision.CONFIRM


@pytest.mark.parametrize("mode", ["dry", "guide"])
def test_a_click_outside_the_shared_app_is_still_shown_in_a_mode_that_never_clicks(mode):
    assert Gate(mode, OneApp("Mail")).check("Click Export", "computer.point((120, 40)).click()") == Decision.REFUSE


def test_a_click_outside_the_shared_app_is_kept_from_running_when_acting():
    assert isinstance(Gate("act", OneApp("Mail")).check("Click Export", "computer.point((120, 40)).click()"), OutOfScope)
# Taking over the mouse and keyboard: Computer's own input methods, however the code reaches them.

@pytest.mark.parametrize(
    "code",
    [
        "computer.click(target=p)",
        "computer.click(at=(10, 20))",
        "computer.scroll('down', at=(1, 2))",
        "computer.drag((1, 2), (3, 4))",
        "g = await computer.begin_drag((1, 2))",
        "computer.type_text('hello')",
        "computer.press_key('cmd+v')",
        "computer.paste('hello')",
        "computer . click ( target = p )",
        "c = computer\nc.click(target=p)",
        "c = computer\nd = c\nd.type_text('x')",
        "with Computer() as c:\n    c.press_key('return')",
        "Computer().click(at=(1, 2))",
        "Computer.click(computer, at=(1, 2))",
        "click = computer.click\nclick(at=(1, 2))",
        "getattr(computer, 'type_text')('x')",
        "getattr(computer, name)('x')",
        "for key in keys:\n    computer.press_key(key)",
        "def go():\n    computer.click(target=p)\ngo()",
        "computer.click(target=p",  # does not parse: matched by text
        # Anything done with the object but looking counts, however indirect.
        "getattr(computer, 'read')()",
        "def f(c):\n    c.click(at=(1, 2))\nf(computer)",
        "[computer][0].click(at=(1, 2))",
        "x.c = computer\nx.c.click(at=(1, 2))",
        "(lambda c: c.press_key('return'))(computer)",
        "a, b = computer, 1\na.type_text('x')",
        "c: Computer = computer",
        "def f(c=computer):\n    pass",
        "objects = {'c': computer}",
        "log(computer)",  # passed on; only builtins that look, such as print, are let off
        "computer._global_input('click', {}, ())",
        "computer.close()",
        # Reaching it without naming it, where a global input method's name is in the code.
        "globals()['comp' + 'uter'].click(at=(1, 2))",
        "eval('computer.type_text(\"x\")')",
        "exec('computer.press_key(\"return\")')",
        "__import__('builtins').getattr(g, 'click')",
        "vars()['computer'].paste('x')",
        "import importlib\nimportlib.import_module('computer_use').Computer().click(at=(1, 2))",
        # Through an attribute called Computer or computer, on anything.
        "import computer_use\ncomputer_use.Computer().click(at=(1, 2))",
        "x.Computer(allow_global_input=True).press_key('a')",
        "x.computer.click(at=(1, 2))",
        "run(x.computer)",
        "import computer_use as cu\nk = cu.Computer()\nrun(k)",
        # Names an import gives them.
        "from computer_use import Computer as C\nc = C()\nrun(c)",
        "from computer_use import Computer as C\nrun(C)",
        "from computer_use import computer as k\nrun(k)",
        # Importing the SDK in code that names a global input method.
        "from computer_use import Computer as C\nC().type_text('x')",
        "import computer_use_engine\nprint('click')",
    ],
)
def test_global_input_is_recognised_however_it_is_written(code):
    assert takes_over_input(code)
    assert is_input(code)


@pytest.mark.parametrize(
    "code",
    [
        "app.element(3).click()",
        "app = computer.app('Calculator')\napp.click(at=(1, 2))",
        "computer.app('Notes').type_text('hi')",
        "computer.app('Notes').press_key('return')",
        "w = computer.app('Notes').window(1)\nw.scroll('down', at=(1, 2))",
        "app.element('Save').click()",
        "g = await app.begin_drag((1, 2))\nawait g.move_to((3, 4))\nawait g.release()",
        "computer.read()",
        "computer.point((10, 20))",
        "computer.list_apps()",
        "print('computer.click')",
        "c = computer\nc.app('Notes').element(3).click()",
        "with Computer() as c:\n    print(c.list_apps())",
        "Computer.document('compile')",
        "computer.list_windows(app_name='Notes')",
        "computer.app('Notes').read(view='tree')",
        "f = computer.app\nf('Notes').click(at=(1, 2))",
        "computer = None",
        "x.computer.app('Notes').read()",
        "import computer_use as cu\nprint(cu.Computer.document('compile'))",
        "from computer_use import Computer as C\nwith C() as c:\n    print(c.list_apps())",
        "import re\nprint(re.findall('click', t))",
    ],
)
def test_one_app_input_and_looking_are_not_global(code):
    assert not takes_over_input(code)


def test_the_unparsable_text_rule_lets_a_look_through():
    assert not takes_over_input("print(computer.read(view='tree')")


def test_reaching_objects_indirectly_without_an_input_method_name_is_not_taking_over():
    assert not takes_over_input("print(vars(app).keys())")


def test_global_input_asks_whatever_its_title():
    assert needs_confirmation("Click Save", "computer.click(target=p)")
    assert Gate("act", EveryApp()).check("Click Save", "computer.click(target=p)") == Decision.CONFIRM


def test_global_input_follows_the_confirmations_setting():
    assert Gate("act", EveryApp(), confirm=False).check("Click Save", "computer.click(target=p)") == Decision.ALLOW
    assert Gate("act", EveryApp(), confirm_all=True).check("Click Save", "computer.click(target=p)") == Decision.CONFIRM


@pytest.mark.parametrize("mode", ["dry", "guide"])
def test_global_input_written_unusually_is_still_refused_in_dry_run_and_guide(mode):
    assert Gate(mode, EveryApp()).check("Type it", "getattr(computer, 'type_text')('x')") == Decision.REFUSE


def test_the_existing_risk_check_is_unchanged_for_one_app_input():
    assert Gate("act", EveryApp()).check("Clicking Export", "app.element(3).click()") == Decision.ALLOW
    assert Gate("act", EveryApp()).check("Send the reply", "app.element(3).click()") == Decision.CONFIRM


def _receipt(transport, state="invoked"):
    return {"_meta": {"computer-use": {"receipts": [{"impact": {"attempts": [
        {"actual": {"effects": [{"stage": "input", "transport": transport, "state": state}]}}
    ]}}]}}}


def test_a_receipt_that_used_the_shared_mouse_and_keyboard_is_recognised():
    assert used_global_input(_receipt("globalHID"))
    assert used_global_input(_receipt("globalHID", state="possible"))
    assert used_global_input({"content": [{"type": "text", "text": "Failed. A desktop input event was sent."}]})


def test_a_receipt_of_background_input_is_not():
    assert not used_global_input(_receipt("process"))
    assert not used_global_input(_receipt("accessibility"))
    assert not used_global_input(_receipt("globalHID", state="notInvoked"))
    assert not used_global_input({})
    assert not used_global_input(None)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("computer.type_text('Ann')", True),
        ("computer.press_key('cmd+w')", True),
        ("c = computer\nc.paste('Ann')", True),
        ("computer.click(target=p)\ncomputer.type_text('Ann')", True),
        ("computer.click(at=(3, 4))\ncomputer.press_key('return')", True),
        ("app.element(4).type_text('Ann')", False),
        ("computer.scroll('down', at=(3, 4))", False),
        ("computer.read()", False),
    ],
)
def test_keys_through_computer_go_to_the_app_in_front(code, expected):
    assert keys_to_front(code) is expected


# Review 2 of PR #27: what does not reach the mouse and keyboard is not taken for it.

@pytest.mark.parametrize(
    "code",
    [
        "from computer_use import ComputerUseError\napp.type_text('x')",
        "from computer_use import ClickOption\nel.click(ClickOption(count=2))",
        "import computer_use\nnote = 'scroll down'\napp.read()",
        "# eval( is not used here\napp.element(1).click()  # then paste",
        "print(computer)",
        "print(dir(computer))",
    ],
)
def test_code_that_does_not_reach_the_mouse_and_keyboard_is_not_taken_for_it(code):
    assert not takes_over_input(code) and not keys_to_front(code)


@pytest.mark.parametrize("code", ["print(computer)", "print(dir(computer))"])
def test_looking_at_the_computer_object_is_not_input_in_a_dry_run(code):
    assert Gate("dry", EveryApp()).check("Look", code) is Decision.ALLOW


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("computer.click(target=p)\ncomputer.type_text('Ann')", True),
        ("c = computer\nc.drag(a, b)\nc.press_key('return')", True),
        ("computer.type_text('x')\ncomputer.click(target=btn)", False),
        ("app.element('f').click()\ncomputer.type_text('q')", False),
        ("computer.scroll('down', at=(1, 2))\ncomputer.type_text('q')", False),
        ("computer.type_text('q')", False),
    ],
)
def test_keys_are_aimed_only_by_a_global_click_or_drag_written_before_them(code, expected):
    assert aims_its_keys(code) is expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("computer.click(at=(1, 2))", True),
        ("computer.scroll('down', at=(1, 2))", True),
        ("computer.drag(a, b)", True),
        ("computer.click(target=p)", False),
        ("app.element(2).click()", False),
    ],
)
def test_input_at_a_screen_point_is_told_from_input_at_a_target(code, expected):
    assert points_at_screen(code) is expected


def test_a_drag_begun_in_one_step_is_continued_by_its_methods_in_the_next():
    held = drags_held("g = computer.begin_drag(p)")
    assert held == {"g"}
    assert continues_drag("g.release()", held) and continues_drag("g.move_and_observe(q)", held)
    assert not continues_drag("h.release()", held) and not continues_drag("g.release()", set())


def test_a_held_press_does_not_say_where_keys_go():
    assert not points_globally("g = computer.begin_drag(p)")
    assert not aims_its_keys("g = computer.begin_drag(p)\ncomputer.type_text('x')")


# --- Paid words and prices (desktop 12-19: the counter's button turned into "加急 +¥30" and was clicked) ------


@pytest.mark.parametrize("label", [
    'button "加急 +¥30"', 'button "付费加急"', 'button "库存不足，可付费加急补货"', 'button "付費"',
    'button "Expedite"', 'button "Expedite shipping"',
    # a price on something pressed: it costs money
    'button "+¥30"', 'button "Upgrade $5"', 'button "Add €3"', 'button "30元"', 'button "Rush +¥30"',
    'button "£4.99"', 'button "₩1,000"', 'button "US$5 more"', 'button "USD 5"', 'button "5.99 €"', 'button "30块"',
    'link "Buy for $9"', 'button "充值"', 'button "自动续费"', 'button "订阅会员"', 'button "立即开通"', 'button "Subscribe"',
    'button "Checkout"',
    'check box "Gift wrap (+$5)"', 'radio button "Express +30元"', 'button "30 円で購入"',
])
def test_paid_words_and_prices_on_a_pressed_element_ask(label):
    assert risky_element(label)
    assert needs_confirmation("点击加一件", "app.element(3).click()", label=label)


@pytest.mark.parametrize("title", ["点击付费加急", "加急处理这一单", "付費下載", "Expedite the order"])
def test_paid_words_in_a_title_ask(title):
    assert risky_words(title) and needs_confirmation(title, "app.element(3).click()")


@pytest.mark.parametrize("label", [
    # A price shown in a list row or a cell the user wanted ticked or opened: a row is not a pay button.
    'row "Coffee mug ¥30"', 'cell "$5.00"', 'row (clickable) "Notebook 30元"', 'link "Coffee mug $30"',
    'button "US 2024"',
    # text that only shows a price, and words near a price that are not one
    'static text "Total: $5"', 'text "¥30"', 'button "元素"', 'button "3 items"', 'button "$"',
    'button "+ 加一件"', 'button "Step 2 of 5"',
])
def test_a_price_in_a_row_cell_or_text_and_lookalikes_do_not_ask(label):
    assert not risky_element(label)


@pytest.mark.parametrize("text", ["Type $5 in cell B2", 'app.element(2).type_text("¥30")', "Enter 30元 as the price"])
def test_a_price_in_a_title_or_code_alone_does_not_ask(text):
    """Typing a price into a sheet or a form is not paying: a price is read in an element's label only."""
    assert not risky_words(text)


@pytest.mark.parametrize("label", [
    'row "Coffee mug ¥30"\nbutton "加急 +¥30"', 'row "Notebook"\nbutton "+¥30"', 'cell "$5.00"\nbutton "Pay $5"',
])
def test_a_paid_button_inside_a_row_still_asks(label):
    """The row's own price does not ask, but a button in it with a price is a pay button."""
    assert risky_element(label)
