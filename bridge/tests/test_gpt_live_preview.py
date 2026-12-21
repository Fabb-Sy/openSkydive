"""Exercise the actual voice switch and pump. No device, key, WebRTC library or network required."""
import asyncio
import base64
import json

import pytest

from openskydive_bridge import live_openai
from openskydive_bridge.live_port import LiveEvent
from openskydive_bridge.live_voice import Ledger, LiveVoice, VoiceHands
from openskydive_bridge.speech_detect import SpeechDetector

QUIET = bytes(640)
LOUD = b"\x00\x40" * 320


async def until(predicate):
    async with asyncio.timeout(1):
        while not predicate():
            await asyncio.sleep(0)


class Peer:
    def __init__(self):
        self.opening = asyncio.Event()
        self.ready = asyncio.Event()
        self.ready.set()
        self.closed = self.muted = False
        self.frames, self.uplink = [], []

    async def open(self, instructions, tools, emit):
        assert not instructions and not tools
        self.emit = emit
        self.opening.set()
        try:
            await self.ready.wait()
        except asyncio.CancelledError:
            await self.close()
            raise

    async def close(self):
        self.closed = True

    async def audio(self, pcm):
        self.uplink.append(pcm)

    def interrupt_playback(self):
        self.muted = True

    def resume_playback(self):
        self.muted = False

    async def frame(self, jpeg, *, permitted):
        self.frames.append((jpeg, permitted))


def setup(*, video=False, cap=5, picture=None):
    events, pauses = [], []
    peer = Peer()

    def forbidden(*args):
        pytest.fail("No tasks, spotter, history, automatic resume or tool calls in a preview")

    hands = VoiceHands(running=lambda: True, status=forbidden, pause=lambda: pauses.append(1),
                       resume=forbidden, stop=forbidden, steer=forbidden, soft_hold=forbidden,
                       release_soft_hold=lambda: False, screen_enabled=lambda: video,
                       may_show=lambda: video, picture=picture)
    voice = LiveVoice(forbidden, hands, events.append, spotter=forbidden,
                      detector_factory=SpeechDetector, cap_usd_per_hour=cap)
    voice.providers = {"gpt-live": lambda: peer}
    assert voice.select_provider("gpt-live") == ""
    voice.turn_on()
    assert [e.type for e in events] == ["live_voice", "voice_ready"]
    assert voice._ledger.hour() == 0
    return voice, peer, events, pauses


async def test_interrupt_stops_playback_but_all_audio_keeps_flowing_and_tools_are_inert():
    voice, peer, events, pauses = setup()
    voice.spent_usd = 1.20  # a different provider's actual spend
    voice.feed(QUIET)
    await until(lambda: voice._backend is not None)
    assert events[-1].fields["connected"] and events[-1].fields["spent_usd"] == .05
    assert voice.spent_usd == 1.20 and voice._ledger.hour() == .05
    await peer.emit(LiveEvent("audio", data=LOUD))
    assert base64.b64decode(events[-1].fields["pcm"]) == LOUD
    for block in (QUIET, LOUD, LOUD, LOUD):
        voice.feed(block)
    await until(lambda: len(peer.uplink) == 4)
    assert pauses == [1] and peer.muted and events[-1].type == "voice_cut"
    assert peer.uplink == [QUIET, LOUD, LOUD, LOUD]
    for _ in range(6):
        voice.feed(QUIET)
    await until(lambda: not peer.muted)
    assert len(peer.uplink) == 10
    await peer.emit(LiveEvent("audio", data=LOUD))
    assert events[-1].type == "voice_audio"
    at = len(events)
    await peer.emit(LiveEvent("heard", text="start a task"))
    await peer.emit(LiveEvent("call", name="start_task", args={"text": "start a task"}))
    await peer.emit(LiveEvent("call", name="resume"))
    assert not voice._lines and len(events) == at
    await voice.turn_off()
    assert peer.closed and not events[-1].fields["on"]
    await peer.emit(LiveEvent("audio", data=LOUD))
    assert events[-1].type == "live_voice"


async def test_slow_handshake_does_not_delay_local_stop_or_replay_queued_speech():
    voice, peer, events, pauses = setup()
    peer.ready.clear()
    voice.feed(LOUD)
    voice.feed(LOUD)
    await peer.opening.wait()
    assert pauses == [1] and not peer.uplink and not voice._backend
    peer.ready.set()
    await until(lambda: voice._backend is not None)
    assert peer.muted and peer.uplink == []
    await peer.emit(LiveEvent("closed"))
    assert not voice.on and peer.closed and not events[-1].fields["on"]


async def test_switch_off_during_connect_closes_before_returning():
    voice, peer, _, _ = setup()
    peer.ready.clear()
    voice.feed(QUIET)
    await peer.opening.wait()
    await voice.turn_off()
    assert peer.closed and voice._backend is None and not peer.uplink


@pytest.mark.parametrize("change_during_capture", [True, False])
async def test_video_rechecks_the_current_permission_before_queue_and_before_send(change_during_capture):
    async def picture():
        if change_during_capture:
            voice.forget()
        return b"task"

    voice, peer, events, _ = setup(video=True, picture=picture)
    voice.feed(QUIET)
    await until(lambda: voice._backend is not None)
    assert voice._ledger.hour() == pytest.approx(.07)
    if change_during_capture:
        assert not peer.frames
    else:
        frame, permitted = peer.frames[0]
        assert frame == b"task" and permitted()
        voice.forget()
        assert not permitted()
    await voice.turn_off()
    assert peer.closed and not events[-1].fields["on"]


async def test_no_opt_in_means_no_camera_capture():
    async def forbidden():
        pytest.fail("No screen permission")
    voice, peer, _, _ = setup(picture=forbidden)
    voice.feed(QUIET)
    await until(lambda: voice._backend is not None)
    assert not peer.frames
    await voice.turn_off()


async def test_budget_and_deadline_prevent_unattended_charges(monkeypatch):
    voice, peer, events, _ = setup(video=True, cap=.06)
    voice.feed(QUIET)
    await until(lambda: not voice.on)
    assert not peer.opening.is_set() and voice._ledger.hour() == 0
    assert not events[-1].fields["on"]
    monkeypatch.setattr(live_openai, "PREVIEW_SECONDS", .05)
    voice, peer, events, _ = setup()
    voice.feed(QUIET)
    await until(lambda: peer.closed)
    assert not voice.on and not events[-1].fields["on"]


def test_preview_budget_shared_between_bridges_and_refuses_a_broken_ledger(tmp_path):
    path = tmp_path / "ledger"
    assert Ledger(path).reserve(.05, .08)
    assert not Ledger(path).reserve(.05, .08)
    assert Ledger(path).hour() == .05
    path.write_text("invalid")
    assert not Ledger(path).reserve(.05, 5)


@pytest.mark.parametrize("failure,expected", [(live_openai.SessionRefused(403), "HTTP 403"),
                                              (RuntimeError("private message"), "Could not connect")])
async def test_failed_connection_is_safe_and_does_not_retry(failure, expected):
    voice, peer, events, _ = setup()

    async def fail(*args):
        raise failure
    peer.open = fail
    voice.feed(QUIET)
    await until(lambda: not voice.on)
    assert expected in events[-1].fields["reason"] and "private message" not in repr(events)
    assert voice._backend is None and voice._ledger.hour() == .05


async def test_gpt_delegation_cannot_invoke_desktop_actions():
    gpt = live_openai.GPTLive({})
    assert not gpt.video
    gpt._ended, gpt._ready = asyncio.Event(), asyncio.Event()
    emitted, sent = [], []

    async def emit(e):
        emitted.append(e)
    gpt._emit = emit
    gpt._channel = type("Channel", (), {"send": lambda self, data: sent.append(json.loads(data))})()
    await gpt._message('{"type":"session.started"}')
    await gpt._message('{"type":"session.delegation.created","delegation":{"id":"request","target":"client"}}')
    assert not emitted and len(sent) == 1
    assert sent[0]["type"] == "session.commentary.append"
    assert sent[0]["delegation_id"] == "request" and "unavailable" in sent[0]["content"]
    assert await gpt.outbound_packets() == {"audio": 0, "video": 0}
