"""``always_ask``: repeated clicking that holds your mouse and keyboard is asked about even with confirmations off."""

from openskydive_bridge.gate import Decision, Gate, OutOfScope
from openskydive_bridge.scope import EveryApp, OneApp

from .test_session import TAKE_OVER, Overlay, Scripted, event

HOLD = ("Click the star repeatedly", 'computer.click(target=computer.app("Game").point((40, 30)))')
LOOK = ("Look at the app", 'computer.app("Game").read(view="image")')


def test_the_gate_asks_whatever_the_confirmation_settings():
    for confirm, confirm_all in ((False, False), (True, False), (False, True)):
        gate = Gate("act", EveryApp(), confirm=confirm, confirm_all=confirm_all)
        assert gate.check(*HOLD, always_ask=True) is Decision.CONFIRM


def test_without_it_nothing_changes():
    assert Gate("act", EveryApp(), confirm=False).check(*HOLD) is Decision.ALLOW
    assert Gate("act", EveryApp()).check(*HOLD) is Decision.CONFIRM


def test_it_never_lets_more_through():
    assert Gate("dry", EveryApp()).check(*HOLD, always_ask=True) is Decision.REFUSE
    assert isinstance(Gate("act", OneApp("Game")).check(*HOLD, always_ask=True), OutOfScope)
    # A read is not input: nothing to ask.
    assert Gate("act", EveryApp(), confirm=False).check(*LOOK, always_ask=True) is Decision.ALLOW


async def test_with_confirmations_off_the_user_is_asked_to_hand_over_the_mouse():
    answers = []

    async def run(on_event, authorize):
        answers.append(await authorize(*TAKE_OVER, always_ask=True))
        return "done"

    overlay = Overlay(Scripted(run), confirm=False)
    await overlay.start()
    await overlay.until("confirm")
    assert overlay.of("confirm") == [
        event("confirm", id="c1", question="Take over your mouse and keyboard to click Save?", allow="Take over"),
    ]
    await overlay.send("answer", task="t1", id="c1", allow=True)
    await overlay.until("done")
    assert answers == [None]


async def test_a_no_means_it_does_not_run():
    answers = []

    async def run(on_event, authorize):
        answers.append(await authorize(*TAKE_OVER, always_ask=True))
        return "done"

    overlay = Overlay(Scripted(run), confirm=False)
    await overlay.start()
    await overlay.until("confirm")
    await overlay.send("answer", task="t1", id="c1", allow=False)
    await overlay.until("done")
    assert answers[0] is not None and "Skip" in answers[0]


# --- the agreement for repeated clicks (``repeat``) and the gate-only question (``probe``) -------------------------

CLICK = 'computer.click(target=computer.app("Wizard").point((195, 214)))'


def authorizer_for(confirm=False):
    from openskydive_bridge.arbiter import Arbiter
    from openskydive_bridge.authorizer import Authorizer
    from openskydive_bridge.confirmation import Confirmations
    from openskydive_bridge.run import Run

    confirmations, questions = Confirmations(), []

    def emit(event):
        if event.type == "confirm":
            questions.append(event.fields["question"])
            confirmations.answer(event.fields["id"], True)

    run = Run("t1", emit)
    arbiter = Arbiter(lambda: confirmations.waiting)
    arbiter.begin(run.say)
    authorizer = Authorizer(run, Gate("act", EveryApp(), confirm=confirm), confirmations, arbiter,
                            on_refused=lambda title, code: None)
    return authorizer, arbiter, questions


async def test_later_clicks_of_the_agreement_are_not_asked_about_even_with_confirmations_on():
    authorizer, _, questions = authorizer_for(confirm=True)
    token = object()
    assert await authorizer("Click Next repeatedly", CLICK, always_ask=True, repeat=token) is None
    for _ in range(3):
        assert await authorizer("Click Next", CLICK, repeat=token) is None
        assert authorizer._step == CLICK  # noqa: SLF001 - noted as the step that takes over, as any asked one
        authorizer.step_ended("tool_result", {"result": "A desktop input event was sent."})
    assert len(questions) == 1 and not authorizer._missed  # noqa: SLF001


async def test_a_pause_ends_the_agreement_even_one_already_resumed():
    from openskydive_bridge.arbiter import pause_button, resume_button
    from openskydive_bridge.authorizer import REPEAT_ENDED

    authorizer, arbiter, questions = authorizer_for()
    token = object()
    assert await authorizer("Click Next repeatedly", CLICK, always_ask=True, repeat=token) is None
    assert await authorizer("Click Next", CLICK, repeat=token) is None
    arbiter.signal(pause_button("Paused"))
    arbiter.signal(resume_button())
    assert await authorizer("Click Next", CLICK, repeat=token) == REPEAT_ENDED
    assert len(questions) == 1


async def test_the_agreement_is_for_that_click_only_and_ends_with_the_task():
    from openskydive_bridge.authorizer import REPEAT_ENDED

    authorizer, _, _ = authorizer_for()
    token = object()
    assert await authorizer("Click Next repeatedly", CLICK, always_ask=True, repeat=token) is None
    elsewhere = 'computer.click(target=computer.app("Wizard").point((12, 34)))'
    assert await authorizer("Click", elsewhere, repeat=token) is None  # another point: the same form
    assert await authorizer("Type", 'computer.type_text("x")', repeat=token) == REPEAT_ENDED
    assert await authorizer("Click", CLICK, repeat=object()) == REPEAT_ENDED
    authorizer.ended(stopped=False)
    assert await authorizer("Click", CLICK, repeat=token) == REPEAT_ENDED


async def test_a_probe_asks_nothing_and_notes_nothing():
    from openskydive_bridge.scope import OneApp

    authorizer, _, questions = authorizer_for(confirm=True)
    assert await authorizer("Click", CLICK, probe=True, always_ask=True) is None
    assert questions == [] and authorizer._step is None  # noqa: SLF001
    authorizer._gate = Gate("act", OneApp("Wizard"))  # noqa: SLF001 - Private mode
    assert "Private mode" in await authorizer("Click", CLICK, probe=True)
