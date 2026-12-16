import asyncio

import pytest

from openskydive_bridge.confirmation import Confirmations, allow_label, question_for, take_over_question


def test_the_question_is_the_title_asked():
    assert question_for("Send the reply") == "Send the reply?"


def test_the_question_does_not_double_its_punctuation():
    assert question_for("Send the reply. ") == "Send the reply?"


def test_the_allow_button_is_the_first_word_of_the_title():
    assert allow_label("send the reply") == "Send"


def test_a_title_with_no_words_still_gets_a_button():
    assert (question_for(""), allow_label("")) == ("Continue?", "Allow")


async def test_asking_waits_for_the_answer_with_the_same_id():
    confirmations = Confirmations()
    request_id, answer = confirmations.open()
    confirmations.answer("someone-else", True)
    assert not answer.done()
    confirmations.answer(request_id, False)
    assert await answer is False


async def test_each_request_has_its_own_id():
    confirmations = Confirmations()
    assert confirmations.open()[0] != confirmations.open()[0]


async def test_an_answer_given_twice_counts_once():
    confirmations = Confirmations()
    request_id, answer = confirmations.open()
    confirmations.answer(request_id, True)
    confirmations.answer(request_id, False)
    assert await answer is True


async def test_a_request_that_was_given_up_on_ignores_a_late_answer():
    confirmations = Confirmations()
    request_id, answer = confirmations.open()
    answer.cancel()
    await asyncio.sleep(0)
    confirmations.answer(request_id, True)
    assert answer.cancelled()


def test_a_title_in_the_ing_form_is_asked_as_an_instruction():
    assert question_for("Sending email to Mara") == "Send email to Mara?"
    assert allow_label("Sending email to Mara") == "Send"


@pytest.mark.parametrize(
    ("gerund", "verb"),
    [("Sending", "Send"), ("Deleting", "Delete"), ("Paying", "Pay"), ("Submitting", "Submit"),
     ("Purchasing", "Purchase"), ("Buying", "Buy"), ("Entering", "Enter"), ("Typing", "Type"),
     ("Emptying", "Empty"), ("Removing", "Remove"), ("Posting", "Post"), ("Publishing", "Publish"),
     ("Transferring", "Transfer"), ("Confirming", "Confirm")],
)
def test_every_risky_ing_word_has_its_plain_verb(gerund, verb):
    assert question_for(f"{gerund} it") == f"{verb} it?" and allow_label(f"{gerund.lower()} it") == verb


def test_only_the_first_word_is_reworded():
    assert question_for("Confirm sending the reply") == "Confirm sending the reply?"


def test_an_ing_word_that_is_not_in_the_table_is_left_alone():
    assert (question_for("Bring the invoice forward"), allow_label("Clicking Send")) == (
        "Bring the invoice forward?", "Clicking",
    )


@pytest.mark.parametrize(
    ("title", "question"),
    [("Click Save", "Take over your mouse and keyboard to click Save?"),
     ("Sending the reply.", "Take over your mouse and keyboard to send the reply?"),
     ("", "Take over your mouse and keyboard?")],
)
def test_a_step_that_takes_over_asks_for_the_mouse_and_keyboard(title, question):
    assert take_over_question(title) == question


def test_a_step_that_types_into_the_app_in_front_names_it():
    assert take_over_question("Type the name", "Contacts") == (
        "Take over your mouse and keyboard to type the name? The keys go to Contacts, the app in front now."
    )
