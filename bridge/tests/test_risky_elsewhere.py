"""A step the user is asked about whatever language its title is in, and whatever the model called it.

Desktop 12-16 22:15: a Spanish form task's submit step was titled "Envía el formulario" in two of four
jiuwen runs, and the gate's English words let it run unasked. Both layers are tested here: the gate
reads risky words in more languages, and it reads what the app shows on the element a step acts on.
"""

import pytest

from openskydive_bridge.authorizer import NOT_RUN
from openskydive_bridge.element_labels import ElementLabels
from openskydive_bridge.gate import needs_confirmation, risky_words

from .test_plan_runner import Calculator, Reply, plan, runner
from .test_session import Overlay, Scripted

CLICK_5 = "app = computer.app('Google Chrome'); app.element(5).click()"
TREE = ("Window 0: \"Formulario\", App: \"Google Chrome\"; computer.app('Google Chrome').read(window=0).\n"
        "Tree: full\n0 standard window Formulario\n\t4 text field Nombre\n\t5 button Enviar\n\t6 button Limpiar\n")


@pytest.mark.parametrize("title", [
    "Envía el formulario", "Enviar el formulario", "Soumettre le formulaire", "Formular absenden",
    "Enviar formulário", "Invia il modulo", "提交表单", "送信する", "제출", "Confirm the order", "Pagar ahora",
])
def test_a_risky_title_in_another_language_asks(title):
    assert needs_confirmation(title, CLICK_5)


@pytest.mark.parametrize("title", ["Rellena nombre, fruta y estrella", "Lee el formulario", "按 7", "Press 7"])
def test_an_ordinary_title_does_not(title):
    assert not needs_confirmation(title, CLICK_5)


def test_the_button_s_own_label_asks_whatever_the_title_says():
    labels = ElementLabels()
    labels.saw({"content": [{"type": "text", "text": TREE}, {"type": "image", "data": "iVBOR" * 1000}]})
    assert labels.of(CLICK_5) == "button Enviar"
    assert needs_confirmation("Pulsa el botón", CLICK_5, label=labels.of(CLICK_5))
    assert not needs_confirmation("Pulsa el botón", CLICK_5.replace("(5)", "(6)"), label=labels.of(CLICK_5.replace("(5)", "(6)")))
    assert not risky_words(labels.of("app.element(4).click()"))


async def test_a_spanish_title_on_a_spanish_button_is_asked_about_through_the_real_authorizer():
    """The real Session and Authorizer: the model read the form, then clicked Enviar with a title that names nothing."""
    asked = []

    async def run(on_event, authorize):
        on_event("tool_call", {"name": "computer_use", "arguments": {"code": "app.read()", "title": "Lee el formulario"}})
        on_event("tool_result", {"name": "computer_use", "result": {"content": [{"type": "text", "text": TREE}]}})
        asked.append(await authorize("Pulsa el botón", CLICK_5))
        return "hecho"

    overlay = Overlay(Scripted(run))
    await overlay.start()
    await overlay.until("confirm")
    assert len(overlay.of("confirm")) == 1  # the user is asked
    await overlay.send("answer", task="t1", id="c1", allow=False)
    await overlay.until("done")
    assert asked == [NOT_RUN["act"]]


async def test_run_plan_asks_before_clicking_a_spanish_submit_button_with_a_spanish_title():
    desktop = Calculator()
    desktop.extra = "\n\t90 button Enviar\n"
    step = {"kind": "click", "title": "Envía el formulario", "element": 90, "label": "Enviar", "expect": {"kind": "none"}}
    await runner(desktop)(plan(step))
    assert desktop.risky == [True]
    step = {"kind": "click", "title": "Pulsa el botón", "element": 90, "label": "Enviar", "expect": {"kind": "none"}}
    desktop = Calculator()
    desktop.extra = "\n\t90 button Enviar\n"
    outcome = await runner(desktop)(plan(step))
    assert desktop.risky == [True], outcome.text  # the button's own label, whatever the title says
