"""Short spoken commands told on this machine (local_words.py) and how cloud voice acts on them (live_voice.py).
No test here loads a model or reaches the network: a fake spotter says what was heard."""

import asyncio

import pytest

from openskydive_bridge.live_port import PAUSE, RESUME, STOP, LiveEvent
from openskydive_bridge.live_voice import HELD_NOT_CAUGHT, NOT_CAUGHT
from openskydive_bridge.local_words import command_of, sounds_like_a_hold

from .test_live_voice import App, Steerable, call, SLOW


@pytest.mark.parametrize("heard, command", [
    ("停一下", PAUSE), ("听一下", PAUSE), ("停", PAUSE), ("请停一下", PAUSE), ("暂停", PAUSE), ("等等", PAUSE),
    ("灯一下", PAUSE), ("停止", PAUSE), ("先停一下吧", PAUSE),
    ("继续", RESUME), ("好的继续吧", RESUME), ("接着做", RESUME),
    ("取消", STOP), ("不做了", STOP), ("停止任务", STOP),
    ("STOP", PAUSE), ("Stop for a moment.", PAUSE), ("wait", PAUSE), ("hold on", PAUSE), ("okay, pause", PAUSE),
    ("go on", RESUME), ("Continue.", RESUME), ("STOP THE TASK", STOP), ("STOP THE TAS", STOP), ("cancel", STOP),
    # going on and cancelling are never matched by sound: a misheard one is no command
    ("记许", None), ("继序", None), ("去消", None), ("continual", None),
    # a command inside a longer sentence is no command
    ("停车场在哪里", None), ("等一下换成第二个", None), ("继续往下滚动然后点下一页", None), ("帮我取消那封邮件的订阅", None),
    ("暂停按钮在哪里", None), ("Pause the video on YouTube.", None), ("Continue reading the article.", None),
    ("Stop by the store and buy some milk.", None), ("Cancel my newsletter subscription.", None),
    ("轻一点", None), ("嗯", None), ("", None), ("OK", None), ("停 the video", None),
])
def test_command_of(heard, command):
    assert command_of(heard) == command


@pytest.mark.parametrize("heard, maybe", [
    ("", True), ("嗯", True), ("轻一点", True), ("听一下", True), ("等一下换成第二个", True), ("停车场在哪里", True),
    ("stop, I mean the other one", True), ("OK", True), ("评了一下", True), ("DON DON", True),
    ("打开设置把亮度调低一点", False), ("Open the calculator and work out twelve times seven", False),
    ("Actually use my work email address instead", False),
])
def test_sounds_like_a_hold(heard, maybe):
    assert sounds_like_a_hold(heard) is maybe


class FakeSpotter:
    """Says what a test wants heard: ``text`` grows as audio comes, ``final`` at the end."""

    def __init__(self, final="", partial=None, fails=False):
        self.final, self.partial, self.fails = final, partial if partial is not None else final, fails
        self.begun = self.fed = 0

    def begin(self):
        self.begun += 1

    def accept(self, pcm):
        if self.fails:
            raise RuntimeError("broken")
        self.fed += len(pcm)
        return self.partial

    def finish(self):
        return self.final


async def spoken(app, pieces=2):
    await app.live.speech_start()
    for _ in range(pieces):
        await app.live.audio(b"\1" * 640)
    await app.live.speech_end()


def to_model(app):
    return [s for s in app.backend.sent if s[0] in ("speech_start", "audio", "speech_end")] if app.backends else []


async def test_a_short_stop_is_done_here_and_no_model_hears_it():
    app = App(spotter=FakeSpotter("听一下"))
    await app.voice_on()
    await app.start()
    await spoken(app)
    assert app.session._arbiter.holder == "voice"  # the spoken pause, not the speaking hold
    assert to_model(app) == []
    assert app.of("voice_intent")[-1].fields == {"intent": PAUSE, "text": "", "heard": "听一下", "done": True, "note": ""}
    await asyncio.sleep(0.01)
    assert app.session._arbiter.paused
    await app.session.close()


async def test_a_short_go_on_is_not_done_here_but_goes_to_the_model():
    app = App(spotter=FakeSpotter("停一下"))
    await app.voice_on()
    await app.start()
    await spoken(app)
    app.live._spotter.final = app.live._spotter.partial = "好的继续吧"
    await spoken(app)
    assert app.session._arbiter.holder == "voice"  # still paused: the model has not answered
    assert to_model(app) == [("speech_start",), ("audio", 640), ("audio", 640), ("speech_end",)]
    await app.backend.says(LiveEvent("heard", text="好的继续吧"), call("resume"), LiveEvent("turn_done"))
    assert not app.session._arbiter.paused
    await app.session.close()


async def test_a_short_cancel_is_not_done_here_and_a_silent_model_leaves_the_task_paused():
    app = App(spotter=FakeSpotter("取消"))
    await app.voice_on()
    await app.start()
    await spoken(app)
    await app.backend.says(LiveEvent("turn_done"))
    assert app.session._running() and app.session._arbiter.holder == "voice"
    assert ("speech_end",) in to_model(app)
    await app.session.close()


async def test_a_sentence_that_is_no_command_goes_to_the_model_from_its_first_piece():
    agent = Steerable([("Reading", "app.read()")] * 3, step_delay=SLOW)
    app = App(agent, spotter=FakeSpotter("打开设置把亮度调低一点", partial="打开"))
    await app.voice_on()
    await app.start()
    await spoken(app, pieces=3)
    assert to_model(app) == [("speech_start",), ("audio", 640), ("audio", 640), ("audio", 640), ("speech_end",)]
    await app.backend.says(LiveEvent("heard", text="打开设置把亮度调低一点"), LiveEvent("turn_done"))
    assert not app.session._arbiter.paused  # nothing asked, nothing like a hold: the task goes on
    await app.session.close()


async def test_a_long_sentence_is_handed_over_while_it_is_spoken():
    app = App(spotter=FakeSpotter("open the settings and turn the brightness down", partial="open the settings and turn"))
    await app.voice_on()
    await app.start()
    await app.live.speech_start()
    await app.live.audio(b"\1" * 640)
    assert to_model(app) == [("speech_start",), ("audio", 640)]  # five words: no command, no more waiting
    await app.live.audio(b"\1" * 640)
    assert to_model(app)[-1] == ("audio", 640) and len(to_model(app)) == 3
    await app.session.close()


async def test_a_missed_stop_keeps_the_task_paused_when_the_model_does_nothing():
    agent = Steerable([("Reading", "app.read()")] * 3, step_delay=SLOW)
    app = App(agent, spotter=FakeSpotter("轻一点"))
    await app.voice_on()
    await app.start()
    await spoken(app)
    await app.backend.says(LiveEvent("heard", text="轻一点"), call("steer", text="轻一点"), LiveEvent("turn_done"))
    assert agent.steered == []
    assert app.of("voice_intent")[-2].fields["note"] == NOT_CAUGHT
    assert app.of("voice_intent")[-1].fields["note"] == HELD_NOT_CAUGHT
    assert app.session._arbiter.holder == "voice"
    await asyncio.sleep(0.01)
    assert app.session._arbiter.paused
    await app.session.close()


async def test_a_missed_stop_keeps_the_task_paused_when_no_reply_comes():
    app = App(spotter=FakeSpotter("嗯"))
    app.session.live._reply_timeout_s = 0.01
    await app.voice_on()
    await app.start()
    await spoken(app)
    await asyncio.sleep(0.05)
    assert app.session._arbiter.holder == "voice"
    await app.session.close()


async def test_a_missed_stop_that_the_model_heard_right_is_paused_by_the_model():
    app = App(spotter=FakeSpotter("挺一点"))
    await app.voice_on()
    await app.start()
    await spoken(app)
    await app.backend.says(LiveEvent("heard", text="停一下"), call("pause"), LiveEvent("turn_done"))
    assert app.session._arbiter.holder == "voice"
    await app.session.close()


async def test_a_broken_spotter_sends_nothing_of_the_sentence_to_the_model():
    # It may have been "停": a short command never leaves the computer, also when the recognizer fails on it
    # (external review, 2026-12-19); test_live_voice_review.py checks the task stays paused.
    app = App(spotter=FakeSpotter("停一下", fails=True))
    await app.voice_on()
    await app.start()
    await spoken(app)
    assert to_model(app) == []
    await app.session.close()


async def test_without_a_spotter_every_sentence_goes_to_the_model_as_before():
    app = App()
    await app.voice_on()
    await app.start()
    await spoken(app)
    assert to_model(app) == [("speech_start",), ("audio", 640), ("audio", 640), ("speech_end",)]
    await app.session.close()


async def test_a_spoken_go_on_never_ends_a_pause_your_hands_or_the_button_made():
    from openskydive_bridge.arbiter import pause_button

    app = App(spotter=FakeSpotter("继续"))
    await app.voice_on()
    await app.start()
    app.session._arbiter.signal(pause_button("Paused"))
    await spoken(app)
    await app.backend.says(LiveEvent("heard", text="继续"), call("resume"), LiveEvent("turn_done"))
    assert app.session._arbiter.paused
    assert app.of("voice_intent")[-1].fields["done"] is False
    await app.session.close()


async def test_a_command_told_here_is_not_in_what_a_later_connection_is_told():
    app = App(spotter=FakeSpotter("停一下"))
    await app.voice_on()
    await app.start()
    await spoken(app)
    assert "停一下" not in app.live._summary()
    await app.session.close()
