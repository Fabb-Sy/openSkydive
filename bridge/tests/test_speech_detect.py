"""The speech onset detectors (speech_detect.py) in noise, and how cloud voice takes back a start that was noise."""

import importlib.util
import math
import random

import pytest

from openskydive_bridge.speech_detect import BLOCK_BYTES, ConfirmDetector, FloorDetector, SpeechDetector, silero_path

from .test_live_voice import App
from .test_local_words import FakeSpotter, to_model


def noise(ms, level, seed=1):
    rng = random.Random(seed)
    n = 16 * ms
    return b"".join(int(max(-32768, min(32767, rng.gauss(0, level)))).to_bytes(2, "little", signed=True) for _ in range(n))


def tone(ms, amplitude=8000):
    return b"".join(int(amplitude * math.sin(2 * math.pi * 220 * i / 16000)).to_bytes(2, "little", signed=True)
                    for i in range(16 * ms))


def feed(detector, pcm):
    edges, speaking = [], []
    for i in range(0, len(pcm), BLOCK_BYTES):
        edges += [e.kind for e in detector.feed(pcm[i:i + BLOCK_BYTES])]
        speaking.append(detector.speaking)
    return edges, speaking


def test_command_duration_counts_gaps_only_when_speech_resumes_and_resets_each_turn():
    detector = SpeechDetector()
    quiet = bytes(BLOCK_BYTES)
    detector.feed(quiet * 30 + tone(1200) + quiet * 20)
    assert detector.speech_s == 1.2
    detector.feed(tone(400))
    assert detector.speech_s == 2.0
    detector.feed(quiet * 25)
    assert detector.speech_s == 0
    detector.feed(tone(40))
    assert detector.speech_s == 0.04


def test_steady_noise_that_comes_on_holds_the_floor_detector_once_then_lets_go():
    edges, speaking = feed(FloorDetector(), b"\0" * 32000 + noise(6000, 1500))
    assert edges == ["start", "end"] and not any(speaking[-100:])


def test_the_first_detector_takes_steady_noise_for_speech_for_good():  # why it is no longer the default
    edges, speaking = feed(SpeechDetector(), b"\0" * 32000 + noise(6000, 1500))
    assert edges == ["start"] and all(speaking[-100:])


def test_the_floor_detector_still_hears_speech_over_the_noise():
    edges, _ = feed(FloorDetector(), noise(4000, 300) + tone(400, 6000) + noise(1000, 300, seed=2))
    assert edges[:2] == ["start", "end"]


class Model:
    """Stands for the Silero model: voiced on the blocks a test says."""

    def __init__(self, voiced):
        self.voiced, self.n = voiced, 0

    def _voiced(self, block):
        self.n += 1
        return self.voiced(self.n)


def test_a_loud_start_the_model_does_not_confirm_is_taken_back():
    detector = ConfirmDetector(model=Model(lambda n: False))
    edges, speaking = feed(detector, b"\0" * 6400 + tone(100) + b"\0" * 32000)
    assert edges == ["start", "cancel"] and not speaking[-1]


def test_a_start_the_model_confirms_lasts_until_the_model_hears_no_more():
    detector = ConfirmDetector(model=Model(lambda n: 11 <= n <= 60))
    edges, speaking = feed(detector, b"\0" * 6400 + tone(1000) + b"\0" * 32000)
    assert edges == ["start", "end"]


def test_the_model_alone_starts_speech_the_floor_does_not_hear():
    detector = ConfirmDetector(model=Model(lambda n: 20 <= n <= 40))
    edges, _ = feed(detector, b"\0" * 64000)
    assert edges == ["start", "end"]


# The model file alone is not enough: the detector also needs the local-words extra (sherpa-onnx, numpy).
SILERO_HERE = silero_path() is not None and all(importlib.util.find_spec(name) for name in ("sherpa_onnx", "numpy"))


@pytest.mark.skipif(not SILERO_HERE, reason="needs silero_vad.onnx, sherpa-onnx and numpy on this machine")
def test_with_the_real_model_clicks_do_not_hold_the_hands_for_good():
    rng = random.Random(3)
    clicks = bytearray(noise(8000, 30))
    for _ in range(64):
        at = rng.randrange(0, len(clicks) // 2 - 200) * 2
        for i in range(96):
            clicks[at + 2 * i:at + 2 * i + 2] = int(max(-32768, min(32767, rng.gauss(0, 12000) * math.exp(-i / 24)))).to_bytes(2, "little", signed=True)
    edges, speaking = feed(ConfirmDetector(), b"\0" * 32000 + bytes(clicks))
    assert sum(speaking) < len(speaking) * 0.5 and "cancel" in edges and not speaking[-1]


async def test_a_start_taken_back_lets_go_of_the_hold_and_sends_nothing():
    app = App(spotter=FakeSpotter(""))
    app.session.live._detector = ConfirmDetector(model=Model(lambda n: False))
    await app.voice_on()
    await app.start()
    for i in range(0, 6400, 640):
        await app.live.listen(b"\0" * 640)
    for i in range(0, len(tone(100)), 640):
        await app.live.listen(tone(100)[i:i + 640])
    assert app.session._arbiter.holder == "voice_soft"
    for _ in range(20):
        await app.live.listen(b"\0" * 640)
    assert not app.session._arbiter.paused and app.live._turn is None and to_model(app) == []
    await app.session.close()


@pytest.mark.skipif(not SILERO_HERE, reason="needs silero_vad.onnx, sherpa-onnx and numpy on this machine")
def test_by_default_the_model_starts_speech_and_clicks_never_hold_the_hands():
    from openskydive_bridge.speech_detect import SileroDetector, default_detector

    assert isinstance(default_detector(), SileroDetector)
    rng = random.Random(3)
    clicks = bytearray(noise(8000, 30))
    for _ in range(64):
        at = rng.randrange(0, len(clicks) // 2 - 200) * 2
        for i in range(96):
            clicks[at + 2 * i:at + 2 * i + 2] = int(max(-32768, min(32767, rng.gauss(0, 12000) * math.exp(-i / 24)))).to_bytes(2, "little", signed=True)
    edges, speaking = feed(default_detector(), b"\0" * 32000 + bytes(clicks))
    assert edges == [] and not any(speaking)


def test_without_the_model_loudness_starts_speech(monkeypatch):
    from openskydive_bridge import speech_detect

    monkeypatch.setattr(speech_detect, "silero_path", lambda: None)
    assert isinstance(speech_detect.default_detector(), FloorDetector)
