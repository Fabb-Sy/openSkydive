import pytest

from openskydive_bridge.preamble import mode_preamble, with_preamble


def test_acting_asks_for_titles_that_name_risky_actions():
    text = mode_preamble("act")
    # (desktop 12-16 22:15) A Spanish request got the title "Envía el formulario", which the gate's English
    # words did not catch: the word that names the risk is asked for in English, whatever the request's language.
    assert "start its title with that English word, even when the rest of the title is in another language" in text
    # No example in another language: one in the prompt is itself a pull towards that language.
    assert "formulario" not in text
    for verb in ("send", "delete", "pay", "submit", "password"):
        assert verb in text.lower()


def test_guide_tells_the_model_to_show_each_step_as_a_call_that_will_not_run():
    text = mode_preamble("guide")
    assert "must not act" in text
    assert "computer_use call" in text
    assert "short imperative title" in text and '"Click Export, top right"' in text
    assert "will not run" in text and "shown to the user one by one" in text
    assert "continue to the next step" in text
    assert "one-line summary" in text


def test_dry_tells_the_model_its_input_calls_are_recorded_as_the_plan():
    text = mode_preamble("dry")
    assert "click or type will not run" in text
    assert "recorded as the plan" in text
    assert "Plan the whole task" in text
    assert "what you would do" in text


def test_the_two_preambles_differ():
    assert mode_preamble("dry") != mode_preamble("guide")


@pytest.mark.parametrize("mode", ["act", "dry", "guide"])
def test_a_preamble_is_one_paragraph(mode):
    assert "\n" not in mode_preamble(mode)


def test_an_unknown_mode_is_an_error():
    with pytest.raises(ValueError):
        mode_preamble("fly")


def test_the_preamble_goes_before_the_request():
    assert with_preamble("guide", "Export this report") == mode_preamble("guide") + "\n\nExport this report"


def test_a_request_to_act_gets_the_title_rule_first():
    assert with_preamble("act", "Export this report") == mode_preamble("act") + "\n\nExport this report"


@pytest.mark.parametrize("mode", ["act", "dry", "guide"])
def test_every_mode_answers_in_the_language_of_the_request(mode):
    assert "same language as the request" in mode_preamble(mode)


def test_guide_asks_for_each_spot_as_numbers_so_the_overlay_can_circle_it():
    assert "computer.point((x, y)) with the numbers written " in mode_preamble("guide")


def test_the_language_rule_comes_right_before_the_request():
    """Offline 12-16: with the rule first and the restart paragraph after it, an English request got French
    or Spanish titles in 6 of 20 model calls; with it last, 0 of 20 (a Chinese request: Chinese, 10 of 10)."""
    for mode in ("act", "dry", "guide"):
        text = with_preamble(mode, "Compute 12 times 7.")
        before, _, request = text.rpartition("\n\n")
        assert request == "Compute 12 times 7."
        assert before.rstrip().endswith("even where your other instructions use another language.")
