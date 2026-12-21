"""Local dictation for the bar's microphone on Windows: speech to text with Whisper, on this computer only.

The app's listener (``src-tauri/src/voice/windows.rs``) runs ``python -m openskydive_bridge.dictation --locale <tag>``
while the bar listens. This process opens the microphone, finds each sentence with the local speech detector
(``speech_detect``), turns it into text with a Whisper model run by sherpa-onnx, and writes one JSON object a line:

* ``{"ready": true}`` once the model is loaded and the microphone is open;
* ``{"text": "...", "final": true}`` for each sentence heard;
* ``{"ended": "<why>", "kind": "lasting" | "passing"}`` when it cannot listen, then it exits.

It exits when its standard input closes: the app stopped listening, or went away. No audio and no text leave the
computer; nothing is written to disk. The model files are not fetched here: ``OPENSKYDIVE_WHISPER_DIR`` names the
folder holding ``*-encoder*.onnx``, ``*-decoder*.onnx`` and ``*-tokens.txt`` (int8 files are preferred).
``OPENSKYDIVE_DICTATION_LANGUAGE`` (a Whisper code such as ``id`` or ``en``) wins over the locale's language.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

from . import speech_detect

MODEL_VARIABLE = "OPENSKYDIVE_WHISPER_DIR"
LANGUAGE_VARIABLE = "OPENSKYDIVE_DICTATION_LANGUAGE"
# For checks without a microphone: these WAV files (16 kHz mono 16-bit, separated by os.pathsep) are heard instead,
# at the pace they were spoken, each after a second of silence. Never set by the app.
WAV_VARIABLE = "OPENSKYDIVE_DICTATION_WAV"
NO_MODEL = "Voice needs a Whisper model: set OPENSKYDIVE_WHISPER_DIR to its folder (see docs/local-voice.md)."
NO_ENGINE = "Voice needs sherpa-onnx, numpy and sounddevice in the bridge (see docs/local-voice.md)."
NO_MICROPHONE = "No microphone could be opened."

END_MS = 800.0  # a pause this long ends a sentence: a breath inside one does not
MIN_SPEECH_S = 0.35  # shorter sounds are a click or a cough, and Whisper makes words up from them
MAX_SPEECH_S = 25.0  # Whisper hears 30 s at a time: a longer sentence is cut here and goes on in the next
# Words Whisper writes for silence or noise it was trained on (subtitles), never what a user dictates alone.
MADE_UP = frozenset({"terima kasih telah menonton", "terima kasih sudah menonton", "terima kasih", "thank you",
                     "thanks for watching", "thank you for watching", "you", "subtitle", "sampai jumpa"})


@dataclass(frozen=True)
class Model:
    encoder: Path
    decoder: Path
    tokens: Path


def find_model(env: Mapping[str, str]) -> Model | None:
    """The Whisper files in the named folder, int8 first; None when the folder or a file is missing."""
    folder = env.get(MODEL_VARIABLE, "").strip()
    if not folder or not Path(folder).is_dir():
        return None

    def pick(pattern: str) -> Path | None:
        found = sorted(Path(folder).glob(pattern), key=lambda path: ("int8" not in path.name, path.name))
        return found[0] if found else None

    encoder, decoder, tokens = pick("*encoder*.onnx"), pick("*decoder*.onnx"), pick("*tokens.txt")
    if encoder is None or decoder is None or tokens is None:
        return None
    return Model(encoder, decoder, tokens)


def language_of(env: Mapping[str, str], locale: str) -> str:
    """The Whisper language code: the variable, else the locale's language ("id-ID" -> "id"), else Indonesian."""
    named = env.get(LANGUAGE_VARIABLE, "").strip().lower()
    if named:
        return named
    return locale.replace("_", "-").split("-")[0].strip().lower() or "id"


def _once(text: str) -> str:
    """The text said once when Whisper repeated it whole ("Tutup jendela ini. Tutup jendela ini."), as large models do
    at the end of short audio; a repeat that does not cover the whole text is kept."""
    words = text.split()
    folded = ["".join(ch for ch in word.lower() if ch.isalnum()) for word in words]
    for size in range(1, len(words) // 2 + 1):
        if all(folded[at] == folded[at % size] for at in range(len(words))):
            return " ".join(words[:size])
    return text


def cleaned(text: str) -> str:
    """The sentence as the bar shows it; empty for what Whisper makes up from silence."""
    text = _once(" ".join(text.split()))
    plain = "".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).strip()
    return "" if not plain or plain in MADE_UP else text


class Sentences:
    """Cuts 16 kHz 16-bit mono audio, fed one 20 ms block at a time, into sentences with the local speech detector.
    A sentence keeps the audio just before its first syllable and the pause that ended it: Whisper hears both ends."""

    def __init__(self, detector: speech_detect._Blocks | None = None):
        self._detector = detector or speech_detect.FloorDetector(end_ms=END_MS)
        self._speech = bytearray()
        self._speaking = False
        self._started_ms = 0.0

    def feed(self, pcm: bytes) -> list[bytes]:
        """The sentences this block finished (usually none)."""
        done: list[bytes] = []
        started = False
        for edge in self._detector.feed(pcm):
            if edge.kind == "start":
                # The onset's preroll already holds this block.
                self._speaking, self._speech, self._started_ms, started = True, bytearray(edge.preroll), edge.at_ms, True
            elif edge.kind in ("end", "cancel") and self._speaking:
                self._speaking = False
                if edge.kind == "end" and edge.at_ms - self._started_ms >= MIN_SPEECH_S * 1000:
                    done.append(bytes(self._speech))
                self._speech = bytearray()
        if self._speaking and not started:
            self._speech += pcm
            if len(self._speech) >= MAX_SPEECH_S * speech_detect.RATE * 2:
                done.append(bytes(self._speech))
                self._speech = bytearray()
        return done


Transcribe = Callable[[bytes], str]


def whisper(model: Model, language: str, threads: int = 0) -> Transcribe:
    """Whisper through sherpa-onnx, on the CPU: half its cores unless told (``threads``)."""
    import numpy as np
    import sherpa_onnx

    recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=str(model.encoder), decoder=str(model.decoder), tokens=str(model.tokens),
        language=language, task="transcribe", num_threads=threads or max(1, (os.cpu_count() or 2) // 2))

    def transcribe(pcm: bytes) -> str:
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        stream = recognizer.create_stream()
        stream.accept_waveform(speech_detect.RATE, samples)
        recognizer.decode_stream(stream)
        return stream.result.text

    return transcribe


def heard(sentences: Iterable[bytes], transcribe: Transcribe, say: Callable[[dict], None]) -> None:
    """Says the text of each sentence, skipping what Whisper made up."""
    for speech in sentences:
        text = cleaned(transcribe(speech))
        if text:
            say({"text": text, "final": True})


def _say(message: dict) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _until_stdin_closes(done: threading.Event) -> None:
    for _ in sys.stdin:
        pass
    done.set()


@contextlib.contextmanager
def _played(paths: list[str], blocks: queue.Queue[bytes], done: threading.Event):
    """Plays recordings into ``blocks`` as a microphone would, one 20 ms block at a time, then silence."""
    import time
    import wave

    silence = b"\0" * speech_detect.BLOCK_BYTES

    def play() -> None:
        for path in paths:
            with wave.open(path) as audio:
                pcm = audio.readframes(audio.getnframes())
            for at in range(0, 50 * speech_detect.BLOCK_BYTES, speech_detect.BLOCK_BYTES):
                blocks.put(silence)
                time.sleep(0.02)
            for at in range(0, len(pcm) - speech_detect.BLOCK_BYTES + 1, speech_detect.BLOCK_BYTES):
                if done.is_set():
                    return
                blocks.put(pcm[at:at + speech_detect.BLOCK_BYTES])
                time.sleep(0.02)
        while not done.is_set():
            blocks.put(silence)
            time.sleep(0.02)

    threading.Thread(target=play, daemon=True).start()
    yield


def listen(env: Mapping[str, str], locale: str, say: Callable[[dict], None] = _say) -> int:
    model = find_model(env)
    if model is None:
        say({"ended": NO_MODEL, "kind": "lasting"})
        return 1
    try:
        import sounddevice
        transcribe = whisper(model, language_of(env, locale))
    except ImportError:
        say({"ended": NO_ENGINE, "kind": "lasting"})
        return 1
    done = threading.Event()
    threading.Thread(target=_until_stdin_closes, args=(done,), daemon=True).start()
    blocks: queue.Queue[bytes] = queue.Queue()
    block_samples = speech_detect.BLOCK_BYTES // 2
    recordings = [path for path in env.get(WAV_VARIABLE, "").split(os.pathsep) if path.strip()]
    try:
        stream = _played(recordings, blocks, done) if recordings else sounddevice.RawInputStream(
            samplerate=speech_detect.RATE, channels=1, dtype="int16", blocksize=block_samples,
            callback=lambda data, *_: blocks.put(bytes(data)))
    except Exception:  # noqa: BLE001 - PortAudio names no stable error type
        say({"ended": NO_MICROPHONE, "kind": "passing"})
        return 1
    sentences = Sentences()
    with stream:
        say({"ready": True})
        while not done.is_set():
            try:
                pcm = blocks.get(timeout=0.2)
            except queue.Empty:
                continue
            heard(sentences.feed(pcm), transcribe, say)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m openskydive_bridge.dictation")
    parser.add_argument("--locale", default="")
    parser.add_argument("--wav", help="transcribe this 16 kHz mono 16-bit WAV file and exit (for checks)")
    args = parser.parse_args(argv)
    if args.wav:
        import time
        import wave

        model = find_model(os.environ)
        if model is None:
            print(NO_MODEL, file=sys.stderr)
            return 1
        started = time.monotonic()
        transcribe = whisper(model, language_of(os.environ, args.locale))
        loaded = time.monotonic()
        with wave.open(args.wav) as audio:
            pcm = audio.readframes(audio.getnframes())
        text = transcribe(pcm)
        print(json.dumps({"text": text, "load_s": round(loaded - started, 2),
                          "transcribe_s": round(time.monotonic() - loaded, 2),
                          "audio_s": round(len(pcm) / 2 / speech_detect.RATE, 2)}, ensure_ascii=False))
        return 0
    return listen(os.environ, args.locale)


if __name__ == "__main__":
    sys.exit(main())
