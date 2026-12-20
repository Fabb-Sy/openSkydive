"""Cloud voice: a spoken task or change that does not say what it acts on ("点它", "click it") is answered with a spoken
question, never passed on (live_voice.which_one). No model, network or key: a fake backend says what the model answers."""

import pytest

from openskydive_bridge.live_port import LiveEvent
from openskydive_bridge.live_voice import CLARIFY_EN, CLARIFY_HELD, CLARIFY_ZH, which_one

from .test_live_voice import SLOW, App, FakeBackend, Steerable, call


@pytest.mark.parametrize("heard", [
    "点它", "点它。", "点那个按钮", "点一下那个按钮", "请点击这个按钮", "把它删掉", "点这里", "那个", "用这个吧", "嗯，点那个",
    "按那个", "打开它", "选这个选项",
    "click it", "Click it.", "click that", "click the button", "press that button", "Click on this one, please", "open it",
    "tap here", "uh, select that", "that one", "this", "the button",
])
def test_an_instruction_with_no_thing_named_asks_which(heard):
    assert which_one(heard) == (CLARIFY_EN if heard[0].isascii() else CLARIFY_ZH)


@pytest.mark.parametrize("heard", [
    "点屏幕上那个红色按钮", "点保存按钮", "改成蓝色", "用上面那个蓝色的圆点画框", "把写着预算的便签拖进框里", "点那个红色的",
    "打开设置", "继续", "等一下", "现在做到哪一步了", "就这样吧", "这个颜色不对，换成蓝色",
    "click the save button", "click the blue one", "open the settings", "click it twice and then save", "what is that",
    "use my work email please", "",
])
def test_an_instruction_that_names_what_it_means_goes_on(heard):
    assert which_one(heard) is None


class Responds(FakeBackend):
    """A backend that can have the model speak after a tool result (Qwen's ``respond``)."""

    async def respond(self, call_id, name, result):
        self.sent.append(("respond", name, result))


async def test_a_vague_steer_is_not_given_to_the_task_and_the_model_is_asked_to_say_which():
    agent = Steerable([("Reading", "app.read()")] * 3, step_delay=SLOW)
    app = App(agent, backend=Responds)
    await app.voice_on()
    await app.start()
    await app.speak("点那个按钮")
    await app.backend.says(call("steer", text="点那个按钮"))
    assert agent.steered == [] and app.of("voice_steer") == []
    intent = app.of("voice_intent")[-1].fields
    assert intent["intent"] == "steer" and intent["done"] is False and intent["note"] == CLARIFY_ZH
    asked = [s for s in app.backend.sent if s[0] == "respond"]
    assert len(asked) == 1 and CLARIFY_ZH in asked[0][2]
    assert not any(s[0] == "tool_result" for s in app.backend.sent)
    # The first reply ends: the sentence waits for the reply that says the question, whose audio is let through.
    await app.backend.says(LiveEvent("turn_done"))
    assert app.live._turn is not None
    await app.backend.says(LiveEvent("audio", data=b"\1\0" * 400))
    assert app.of("voice_audio")
    # That reply can do nothing: its call is dropped.
    await app.backend.says(call("steer", text="点那个按钮"), LiveEvent("turn_done"))
    assert agent.steered == []
    assert app.live._turn is None
    # The task stays paused: the user says which, or continue.
    held = app.of("voice_intent")[-1].fields
    assert held["intent"] == "pause" and held["done"] is True and held["note"] == CLARIFY_HELD
    assert app.session._arbiter.paused
    await app.session.close()


async def test_a_vague_task_starts_nothing_and_a_backend_without_respond_gets_the_question_as_its_result():
    app = App()
    await app.voice_on()
    await app.speak("click it")
    await app.backend.says(call("start_task", text="Click it"), LiveEvent("turn_done"))
    assert app.of("voice_request") == []
    assert app.of("voice_intent")[-1].fields["note"] == CLARIFY_EN
    results = [s for s in app.backend.sent if s[0] == "tool_result"]
    assert len(results) == 1 and CLARIFY_EN in results[0][2]
    assert app.live._turn is None


async def test_a_steer_that_says_which_still_goes_to_the_task():
    agent = Steerable([("Reading", "app.read()")] * 3, step_delay=SLOW)
    app = App(agent, backend=Responds)
    await app.voice_on()
    await app.start()
    await app.speak("点屏幕上那个红色按钮")
    await app.backend.says(call("steer", text="点屏幕上那个红色按钮"), LiveEvent("turn_done"))
    assert len(agent.steered) == 1 and agent.steered[0].endswith("点屏幕上那个红色按钮")
    assert not any(s[0] == "respond" for s in app.backend.sent)
    await app.session.close()


async def test_a_vague_sentence_the_model_answers_without_a_call_keeps_the_task_paused_all_the_same():
    agent = Steerable([("Reading", "app.read()")] * 3, step_delay=SLOW)
    app = App(agent)
    await app.voice_on()
    await app.start()
    await app.speak("点它")
    await app.backend.says(LiveEvent("said", text="你指的是哪个？"), LiveEvent("turn_done"))
    assert agent.steered == [] and app.session._arbiter.paused
    assert app.of("voice_intent")[-1].fields["note"] == CLARIFY_HELD
    await app.session.close()


async def test_the_backend_learns_whether_voice_paused_the_task():
    class Bound(FakeBackend):
        def bind_task_state(self, running, paused=None, asked=None):
            self.running, self.paused = running, paused

    app = App(backend=Bound)
    await app.voice_on()
    await app.start()
    await app.speak("wait a moment")
    await app.backend.says(call("pause"), LiveEvent("turn_done"))
    assert app.backend.running() and app.backend.paused()
    await app.speak("go on please")
    await app.backend.says(call("resume"), LiveEvent("turn_done"))
    assert not app.backend.paused()
    await app.session.close()


async def test_saying_which_after_the_question_changes_the_task_and_it_stays_paused_until_continue():
    # Review 2026-12-21: the answer is a change like any other; the voice pause stays until "continue".
    agent = Steerable([("Reading", "app.read()")] * 3, step_delay=SLOW)
    app = App(agent)
    await app.voice_on()
    await app.start()
    await app.speak("点它")
    await app.backend.says(LiveEvent("turn_done"))
    assert app.session._arbiter.paused
    await app.speak("点屏幕上那个红色按钮")
    await app.backend.says(call("steer", text="点屏幕上那个红色按钮"), LiveEvent("turn_done"))
    assert len(agent.steered) == 1 and app.session._arbiter.paused
    await app.speak("好了，继续吧")
    await app.backend.says(call("resume"), LiveEvent("turn_done"))
    assert not app.session._arbiter.paused
    await app.session.close()


async def test_the_answer_to_the_question_goes_on_with_the_sentence_it_answers():
    agent = Steerable([("Reading", "app.read()")] * 3, step_delay=SLOW)
    app = App(agent, backend=Responds)
    await app.voice_on()
    await app.start()
    await app.speak("点那个按钮")
    await app.backend.says(call("steer", text="点那个按钮"), LiveEvent("turn_done"), LiveEvent("turn_done"))
    # "红色那个" alone is short but answers the question: the task gets both sentences, the model's text matched to the answer.
    await app.speak("红色那个")
    await app.backend.says(call("steer", text="红色那个"), LiveEvent("turn_done"))
    assert len(agent.steered) == 1 and agent.steered[0].endswith("点那个按钮，红色那个")
    assert app.of("voice_intent")[-1].fields["text"] == "点那个按钮，红色那个"
    # Only the very next sentence: a later change goes alone.
    await app.speak("然后把它保存一下")
    await app.backend.says(call("steer", text="然后把它保存一下"), LiveEvent("turn_done"))
    assert agent.steered[-1].endswith("然后把它保存一下") and "红色" not in agent.steered[-1]
    await app.session.close()


async def test_an_answer_after_another_sentence_or_another_task_goes_alone():
    app = App()
    await app.voice_on()
    await app.speak("click it")
    await app.backend.says(call("start_task", text="Click it"), LiveEvent("turn_done"))
    await app.speak("what can you do")
    await app.backend.says(LiveEvent("turn_done"))
    await app.speak("open the settings please")
    await app.backend.says(call("start_task", text="open the settings please"), LiveEvent("turn_done"))
    assert app.of("voice_request")[-1].fields["text"] == "open the settings please"


async def test_a_still_vague_answer_is_asked_again_and_a_clear_one_after_it_joins_only_the_last():
    app = App()
    await app.voice_on()
    await app.speak("click it")
    await app.backend.says(call("start_task", text="Click it"), LiveEvent("turn_done"))
    await app.speak("that one")
    await app.backend.says(call("start_task", text="That one"), LiveEvent("turn_done"))
    assert app.of("voice_request") == [] and app.of("voice_intent")[-1].fields["note"] == CLARIFY_EN
    await app.speak("the blue save button")
    await app.backend.says(call("start_task", text="the blue save button"), LiveEvent("turn_done"))
    assert app.of("voice_request")[-1].fields["text"] == "that one, the blue save button"


def test_joined_keeps_both_sentences_in_the_users_words():
    from openskydive_bridge.live_voice import joined
    assert joined("点那个按钮。", "红色那个") == "点那个按钮，红色那个"
    assert joined("click it.", "the blue one") == "click it, the blue one"


async def test_the_backend_learns_that_the_user_was_asked_which_until_the_next_sentence_ends():
    class Bound(Responds):
        def bind_task_state(self, running, paused=None, asked=None):
            self.asked = asked

    app = App(backend=Bound)
    await app.voice_on()
    await app.start()
    await app.speak("点那个按钮")
    await app.backend.says(call("steer", text="点那个按钮"), LiveEvent("turn_done"), LiveEvent("turn_done"))
    assert app.backend.asked()
    await app.speak("现在做到哪一步了")
    await app.backend.says(LiveEvent("turn_done"))
    assert not app.backend.asked()
    await app.session.close()
