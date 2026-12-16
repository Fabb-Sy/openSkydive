import pytest

import json

from openskydive_bridge.openjiuwen_shapes import AgentFailed, answer_text, as_sent, read_call


def test_a_tool_call_gives_its_title_and_code():
    call = read_call({"title": "Clicking Export", "code": "app.element(3).click()"})
    assert call is not None and (call.title, call.code) == ("Clicking Export", "app.element(3).click()")


def test_arguments_may_arrive_as_json_text():
    call = read_call('{"title": "Reading", "code": "app.read()"}')
    assert call is not None and call.arguments == {"title": "Reading", "code": "app.read()"}


def test_a_call_without_a_title_reads_as_an_untitled_call():
    call = read_call({"code": "app.read()"})
    assert call is not None and call.title == ""


def test_checked_arguments_go_back_in_the_form_they_came():
    text = '{"title": "Reading", "code": "app.read()"}'
    call = read_call(text)
    assert call is not None
    assert json.loads(as_sent(call, text)) == {"title": "Reading", "code": "app.read()"}
    assert as_sent(call, dict(call.arguments)) == {"title": "Reading", "code": "app.read()"}


def test_checked_text_keeps_its_letters_as_written():
    call = read_call({"title": "Café", "code": 'app.type_text("Grüße")'})
    assert call is not None and "Grüße" in as_sent(call, "{}")


@pytest.mark.parametrize(
    "arguments",
    [None, "", "not json", "[]", {"code": 3}, {"title": None}, '{"title": "Read", "code": "computer.read()"'],
)
def test_arguments_that_cannot_be_read_are_no_call(arguments):
    assert read_call(arguments) is None


def test_the_answer_is_the_output_of_the_result():
    assert answer_text({"output": " Saved Q3-revenue.pdf to Desktop\n", "result_type": "answer"}) == (
        "Saved Q3-revenue.pdf to Desktop"
    )


def test_an_error_result_is_a_failure_with_its_message():
    with pytest.raises(AgentFailed) as error:
        answer_text({"output": "The model did not answer", "result_type": "error"})
    assert str(error.value) == "The model did not answer"


def test_an_error_result_with_no_message_still_says_something():
    with pytest.raises(AgentFailed) as error:
        answer_text({"result_type": "error"})
    assert str(error.value) == "The agent could not finish"


@pytest.mark.parametrize("result", [None, {}, {"output": ""}, "  "])
def test_an_empty_result_gets_a_plain_answer(result):
    assert answer_text(result) == "Done"


def test_a_bare_text_result_is_the_answer():
    assert answer_text("All set") == "All set"
