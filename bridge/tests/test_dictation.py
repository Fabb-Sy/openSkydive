"""Local dictation: sentences cut from audio, Whisper's made-up words dropped, model and language found. No model and
no microphone are used: a stand-in transcribes."""
import math
import struct

from openskydive_bridge import dictation
from openskydive_bridge.speech_detect import BLOCK_BYTES, RATE, SpeechDetector


def tone(seconds: float, loud: int = 8000) -> bytes:
    n = int(RATE * seconds)
    return struct.pack(f"<{n}h", *(int(loud * math.sin(2 * math.pi * 220 * i / RATE)) for i in range(n)))


def silence(seconds: float) -> bytes:
    return b"\0\0" * int(RATE * seconds)


def fed(sentences: dictation.Sentences, pcm: bytes) -> list[bytes]:
    done = []
    for at in range(0, len(pcm), BLOCK_BYTES):
        done += sentences.feed(pcm[at:at + BLOCK_BYTES])
    return done


def test_a_sentence_ends_after_a_pause_and_a_breath_inside_it_does_not():
    sentences = dictation.Sentences()
    done = fed(sentences, silence(1.0) + tone(0.8) + silence(0.3) + tone(0.8) + silence(1.2))
    assert len(done) == 1
    # The preroll, both halves and the breath, and the pause that ended it.
    assert 2.6 <= len(done[0]) / 2 / RATE <= 3.2


def test_a_click_is_too_short_to_be_a_sentence():
    assert fed(dictation.Sentences(), silence(1.0) + tone(0.1) + silence(1.2)) == []


def test_a_very_long_sentence_is_cut_so_whisper_hears_all_of_it():
    # The loudness detector: the default one takes a steady tone this long for noise, as it should.
    sentences = dictation.Sentences(SpeechDetector(end_ms=dictation.END_MS))
    done = fed(sentences, silence(1.0) + tone(dictation.MAX_SPEECH_S + 3) + silence(1.2))
    assert len(done) == 2
    assert len(done[0]) / 2 / RATE >= dictation.MAX_SPEECH_S


def test_words_whisper_makes_up_from_silence_are_dropped():
    assert dictation.cleaned("  Buka   Notepad, lalu ketik halo. ") == "Buka Notepad, lalu ketik halo."
    assert dictation.cleaned("Terima kasih telah menonton!") == ""
    assert dictation.cleaned("...") == ""
    assert dictation.cleaned("Simpan file ini di folder dokumen. Simpan file ini di folder dokumen.") == \
        "Simpan file ini di folder dokumen."
    assert dictation.cleaned("Tutup jendela ini Tutup jendela ini Tutup") == "Tutup jendela ini"
    assert dictation.cleaned("Halo halo Bandung") == "Halo halo Bandung"
    said = []
    dictation.heard([b"a", b"b"], lambda pcm: {b"a": "Thank you.", b"b": "Buka kalkulator"}[pcm], said.append)
    assert said == [{"text": "Buka kalkulator", "final": True}]


def test_the_language_is_the_named_one_else_the_locales_else_indonesian():
    assert dictation.language_of({}, "id-ID") == "id"
    assert dictation.language_of({}, "en_US") == "en"
    assert dictation.language_of({}, "") == "id"
    assert dictation.language_of({dictation.LANGUAGE_VARIABLE: " ID "}, "en-US") == "id"


def test_the_model_files_are_found_int8_first(tmp_path):
    assert dictation.find_model({}) is None
    assert dictation.find_model({dictation.MODEL_VARIABLE: str(tmp_path)}) is None
    for name in ("small-encoder.onnx", "small-encoder.int8.onnx", "small-decoder.int8.onnx", "small-tokens.txt"):
        (tmp_path / name).write_bytes(b"")
    model = dictation.find_model({dictation.MODEL_VARIABLE: str(tmp_path)})
    assert model == dictation.Model(tmp_path / "small-encoder.int8.onnx", tmp_path / "small-decoder.int8.onnx",
                                    tmp_path / "small-tokens.txt")


def test_without_a_model_it_says_why_and_stops():
    said = []
    assert dictation.listen({}, "id-ID", said.append) == 1
    assert said == [{"ended": dictation.NO_MODEL, "kind": "lasting"}]


def test_recordings_stand_in_for_the_microphone(tmp_path, monkeypatch):
    import sys
    import time
    import types
    import wave

    path = tmp_path / "said.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        audio.writeframes(tone(0.8))
    for name in ("small-encoder.int8.onnx", "small-decoder.int8.onnx", "small-tokens.txt"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setitem(sys.modules, "sounddevice", types.ModuleType("sounddevice"))  # never opened
    monkeypatch.setattr(dictation, "whisper", lambda model, language: lambda pcm: f"heard {len(pcm) // 32000} s")
    said = []
    # The app closes the input after a while: here four seconds, time for one second of silence and the tone.
    monkeypatch.setattr(dictation, "_until_stdin_closes", lambda done: (time.sleep(4), done.set()))
    env = {dictation.MODEL_VARIABLE: str(tmp_path), dictation.WAV_VARIABLE: str(path)}
    assert dictation.listen(env, "id-ID", said.append) == 0
    assert said[0] == {"ready": True}
    assert said[1]["text"].startswith("heard ")
