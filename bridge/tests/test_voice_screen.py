"""Pictures for cloud voice (voice_screen.py, LiveVoice's picture per sentence, the session's switches) and the task's
progress told to the Qwen voice session. Offline: a fake model, a fake desktop, made-up pictures."""
import asyncio
import base64
import io
import json

from PIL import Image

from openskydive_bridge.driver import Driving
from openskydive_bridge.live_port import LiveEvent
from openskydive_bridge.live_qwen import PROGRESS_NOTE, QwenLive
from openskydive_bridge.protocol import parse_command
from openskydive_bridge.scope import EveryApp, OneApp
from openskydive_bridge.voice_screen import IDLE_CODE, IDLE_SIZE, SIZE, LatestPicture, picture_of_result, small_jpeg

from .test_live_voice import SLOW, App, Steerable


def png(width=1280, height=720, colour=(30, 120, 220)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(out, "PNG")
    return out.getvalue()


def data_url(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode()


def size_of(jpeg: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(jpeg)).size


class SeeingAgent(Steerable):
    """A task agent whose model has been given a picture of its window."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.pictures = LatestPicture()
        self.pictures.seen([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": data_url(png())}}]}])


class Desktop:
    """The driver behind the session: answers a read of the screen with one picture."""

    def __init__(self, result=None):
        self.calls = []
        self.result = result or {"content": [{"type": "text", "text": "Desktop"},
                                             {"type": "image", "data": base64.b64encode(png()).decode(),
                                              "mimeType": "image/png"}]}

    async def call(self, title, code):
        self.calls.append(code)
        return self.result


def app_with(agent=None, scope=EveryApp(), desktop=None, **voice):
    app = App(agent or SeeingAgent([("Reading", "app.read()")] * 3, step_delay=SLOW), scope=scope, **voice)
    app.desktop = desktop or Desktop()
    app.session._driving = Driving(app.desktop, lambda answer: None)
    return app


async def say(app, heard="what is on the screen", pieces=3):
    await app.live.speech_start()
    for _ in range(pieces):
        await asyncio.sleep(0.01)  # 20 ms pieces in real life: the picture taken at onset is ready by the next one
        await app.live.audio(b"\0" * 3200)
    await app.backend.says(LiveEvent("heard", text=heard))
    await app.live.speech_end()
    await app.backend.says(LiveEvent("turn_done"))


def frames(app):
    return [s[1] for b in app.backends for s in b.sent if s[0] == "frame"]


# --- the picture ------------------------------------------------------------------------------------------
def test_a_picture_is_scaled_to_fit_640_by_360():
    assert size_of(small_jpeg(png(2560, 1600))) == (576, 360)
    assert size_of(small_jpeg(png(1280, 720))) == SIZE
    assert size_of(small_jpeg(png(300, 200))) == (300, 200)  # never scaled up
    assert small_jpeg(b"not a picture") is None


def test_the_newest_picture_the_task_model_was_given_is_kept_until_forgotten():
    latest = LatestPicture()
    assert latest.take() is None
    latest.seen([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": data_url(png(colour=(255, 0, 0)))}}]},
                 {"role": "tool", "content": "text only"},
                 {"role": "user", "content": [{"type": "text", "text": "window"},
                                              {"type": "image_url", "image_url": {"url": data_url(png(colour=(0, 0, 255)))}}]}])
    picked = Image.open(io.BytesIO(latest.take())).getpixel((10, 10))
    assert picked[2] > 200 and picked[0] < 50  # the blue one, the newest
    latest.seen([{"role": "assistant", "content": "no picture in this call"}])
    assert latest.take() is not None
    latest.forget()
    assert latest.take() is None


def test_a_driver_read_gives_a_picture_only_when_it_has_exactly_one():
    one = Desktop().result
    assert size_of(picture_of_result(one)) == IDLE_SIZE  # the whole screen: larger than the task's picture
    assert picture_of_result({**one, "isError": True}) is None
    assert picture_of_result({"content": [{"type": "text", "text": "no picture"}]}) is None
    assert picture_of_result({"content": one["content"] + one["content"][1:]}) is None


def test_the_switches_are_booleans_on_the_overlay_line_only():
    line = {"dir": "command", "type": "set_live_voice", "on": True, "voice_screen": True, "voice_screen_idle": False}
    assert parse_command(json.dumps(line)) is not None
    assert parse_command(json.dumps({**line, "voice_screen": "yes"})) is None
    assert parse_command(json.dumps({**line, "voice_screen_idle": 1})) is None


# --- while a task runs ------------------------------------------------------------------------------------
async def test_off_by_default_no_picture_with_a_sentence():
    app = app_with()
    await app.voice_on()
    await app.start()
    await say(app)
    await app.session.close()
    app2 = app_with()
    await app2.voice_on()
    await say(app2)  # no task
    assert frames(app) == [] and frames(app2) == [] and app2.desktop.calls == []
    await app2.session.close()


async def test_with_voice_screen_one_small_picture_of_the_task_goes_with_each_sentence():
    app = app_with()
    await app.voice_on(voice_screen=True)
    await app.start()
    await say(app)
    sent = frames(app)
    assert len(sent) == 1 and size_of(sent[0]) == SIZE
    assert app.desktop.calls == []  # no new capture while a task runs: the picture its model already had
    assert ("live_picture", {"turn": 1, "bytes": len(sent[0]), "task": True}) in app.marks
    await app.session.close()


async def test_no_picture_without_speech_and_none_between_sentences():
    app = app_with()
    await app.voice_on(voice_screen=True, voice_screen_idle=True)
    await app.start()
    await asyncio.sleep(0.05)  # a task runs, nobody speaks
    assert app.backends == [] and app.desktop.calls == []
    await say(app)
    await app.backend.says(LiveEvent("turn_done"))
    await asyncio.sleep(0.05)
    assert len(frames(app)) == 1  # only the one with the sentence
    await app.session.close()


async def test_a_sentence_whose_picture_was_not_ready_goes_without_one_and_its_end_does_not_wait():
    class Slow(Desktop):
        async def call(self, title, code):
            self.calls.append(code)
            await asyncio.sleep(10)

    app = app_with(desktop=Slow())
    await app.voice_on(voice_screen_idle=True)
    await asyncio.wait_for(say(app), 1)
    await asyncio.sleep(0)
    assert frames(app) == [] and app.desktop.calls == [IDLE_CODE]
    await app.session.close()


async def test_private_mode_and_one_shared_app_block_every_picture():
    app = app_with()
    await app.voice_on(voice_screen=True, voice_screen_idle=True)
    await app.start()
    await app.live.speech_start()
    await app.live.audio(b"\0" * 3200)
    await app.send("private_mode", on=True)  # cloud voice goes off at once, and no picture may go
    assert not app.live.on
    assert not app.session._may_show_task() and not app.session._may_show_idle()
    assert await app.session._voice_picture() is None
    await asyncio.sleep(0.01)
    assert frames(app) == []
    await app.session.close()

    app = app_with(scope=OneApp("Notes"))
    await app.voice_on(voice_screen=True, voice_screen_idle=True)  # refused while one app is shared
    assert not app.live.on
    assert not app.session._may_show_idle() and not app.session._may_show_task()
    assert await app.session._voice_picture() is None and app.desktop.calls == []
    await app.session.close()


async def test_a_paused_task_shows_nothing():
    app = app_with()
    await app.voice_on(voice_screen=True)
    await app.start()
    await app.send("pause", task="t1")
    await say(app, heard="what is this")
    assert frames(app) == []
    await app.session.close()


# --- with no task -------------------------------------------------------------------------------------------
async def test_with_no_task_a_picture_goes_only_with_its_own_switch():
    app = app_with()
    await app.voice_on(voice_screen=True)  # the task switch alone: nothing with no task
    await say(app)
    assert frames(app) == [] and app.desktop.calls == []
    await app.session.close()

    app = app_with()
    await app.voice_on(voice_screen_idle=True)
    await say(app)
    sent = frames(app)
    assert app.desktop.calls == [IDLE_CODE] and len(sent) == 1 and size_of(sent[0]) == IDLE_SIZE
    await app.session.close()

    app = app_with()
    await app.voice_on(voice_screen_idle=True)  # the idle switch alone: nothing while a task runs
    await app.start()
    await say(app)
    assert frames(app) == []
    await app.session.close()


async def test_private_mode_chosen_while_the_screen_was_read_keeps_it_here():
    app = app_with()

    class Racing(Desktop):
        async def call(self, title, code):
            self.calls.append(code)
            await app.send("private_mode", on=True)
            return self.result

    app.desktop = Racing()
    app.session._driving = Driving(app.desktop, lambda answer: None)
    await app.voice_on(voice_screen_idle=True)
    assert await app.session._voice_picture() is None
    await app.session.close()


async def test_turning_voice_off_forgets_both_switches():
    app = app_with()
    await app.voice_on(voice_screen=True, voice_screen_idle=True)
    await app.send("set_live_voice", on=False)
    await app.voice_on(voice_provider="qwen")
    await say(app)
    assert frames(app) == [] and app.desktop.calls == []
    await app.session.close()


async def test_a_short_command_kept_on_this_machine_takes_no_picture_with_it():
    class Spotter:
        def begin(self):
            self.text = ""

        def accept(self, pcm):
            return "停"

        def finish(self):
            return "停"

    app = app_with(spotter=Spotter())
    await app.voice_on(voice_screen=True, voice_screen_idle=True)
    await app.start()
    await say(app, heard="停", pieces=2)
    assert frames(app) == []
    await app.session.close()


# --- progress for the Qwen voice session ---------------------------------------------------------------------
class Sink:
    def __init__(self):
        self.sent = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))


def qwen(running=True, progress="2 steps so far; the last one: Clicking Export"):
    q = QwenLive({"DASHSCOPE_REGION": "cn-beijing"})
    q.ws = sink = Sink()
    q.bind_task_state(lambda: running)
    line = [progress]
    q.bind_progress(lambda: line[0])
    return q, sink, line


def notes(sink):
    return [m["item"]["content"][0]["text"] for m in sink.sent
            if m["type"] == "conversation.item.create" and m["item"].get("type") == "message"]


async def test_progress_is_told_as_status_before_a_sentence_when_it_changed():
    q, sink, line = qwen()
    await q.speech_start()
    assert notes(sink) == [PROGRESS_NOTE + "2 steps so far; the last one: Clicking Export"]
    assert sink.sent.index(next(m for m in sink.sent if m["type"] == "conversation.item.create")) < len(sink.sent)
    q.speaking = False
    await q.speech_start()  # unchanged: not told again
    assert len(notes(sink)) == 1
    line[0] = "3 steps so far; the last one: Typing a name"
    await q.speech_start()
    assert notes(sink)[-1].endswith("Typing a name") and len(notes(sink)) == 2


async def test_no_progress_with_no_task_or_none_bound():
    q, sink, _ = qwen(running=False)
    await q.speech_start()
    assert notes(sink) == []
    q = QwenLive({"DASHSCOPE_REGION": "cn-beijing"})
    q.ws = sink = Sink()
    q.bind_task_state(lambda: True)
    await q.speech_start()
    assert notes(sink) == []


async def test_the_session_says_the_step_count_and_the_last_step():
    app = app_with()
    hands = app.session.live._hands
    assert hands.progress() == ""
    await app.voice_on(voice_screen=True)
    await app.start()
    for _ in range(100):
        if app.session._run.last_step is not None:
            break
        await asyncio.sleep(0.01)
    assert hands.progress().startswith("1 step so far; the last one: Reading")
    await app.session.close()


async def test_progress_goes_only_with_the_task_picture_switch():
    app = app_with()
    await app.voice_on(voice_screen_idle=True)
    await app.start()
    for _ in range(100):
        if app.session._run.last_step is not None:
            break
        await asyncio.sleep(0.01)
    assert app.session.live._hands.progress() == ""  # step titles are written from the screen
    await app.session.close()


async def test_the_switches_count_only_for_the_qwen_voice_session():
    app = app_with()
    await app.send("set_live_voice", on=True, voice_screen=True, voice_screen_idle=True)  # Gemini, the default
    await app.start()
    await say(app)
    assert frames(app) == [] and not app.session._voice_screen and not app.session._voice_screen_idle
    await app.session.close()


async def test_a_picture_of_the_whole_screen_never_goes_as_the_tasks():
    app = app_with()
    await app.voice_on(voice_screen=True, voice_screen_idle=True)
    await app.live.speech_start()  # no task: the whole screen is read
    for _ in range(3):
        await asyncio.sleep(0.01)
    turn = app.live._turn
    assert turn.picture.done() and not turn.picture_of_task
    await app.start()  # a task starts before the sentence reaches the model
    await app.live.audio(b"\0" * 3200)
    await app.backend.says(LiveEvent("heard", text="what is this"))
    await app.live.speech_end()
    assert frames(app) == []
    await app.session.close()


async def test_a_screen_read_not_back_in_time_is_left_to_finish_not_cancelled():
    finished = []

    class Slow(Desktop):
        async def call(self, title, code):
            self.calls.append(code)
            await asyncio.sleep(1.7)
            finished.append(True)
            return self.result

    app = app_with(desktop=Slow())
    await app.voice_on(voice_screen_idle=True)
    assert await app.session._voice_picture() is None
    await asyncio.sleep(0.4)
    assert finished == [True]
    await app.session.close()
