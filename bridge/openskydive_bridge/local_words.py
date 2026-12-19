"""Short spoken commands told on this machine: stop, wait, go on, cancel, in Chinese and English.

The hands already stop when the user starts speaking (``speech_detect``). This decides, when the sentence ends,
whether it was only one of these commands; if so ``LiveVoice`` acts on it here and no model hears it. On
2026-12-18 a synthetic "停一下" was heard as "轻一点" by the cloud model 3 times in 4: stopping cannot depend on
a model far away hearing two syllables right.

How: a small streaming recognizer (``Spotter``, by default sherpa-onnx with the X-ASR 160 ms Chinese and English
model, open weights, Apache-2.0, run on this machine, nothing sent) writes down the sentence as it is spoken,
and ``command_of`` matches the *whole* sentence against the lists below, so "停车场在哪里" or "pause the video"
is not a command. It errs one way only:

* **Toward holding.** A word that holds (停, 等等, wait) is matched by its sound, tones aside: the recognizer
  hears "停一下" as "听一下", and holding by mistake costs a word ("继续") to undo.
* **Never toward acting.** Going on and cancelling are matched by their exact words: a misheard one is no command
  and goes to the model; the hands stay held meanwhile.

``sounds_like_a_hold`` says whether a sentence that was no command was still short or had a holding word in it:
then a turn that ends with nothing done keeps the task paused (``LiveVoice``) instead of letting it go on.

The model is not downloaded by the bridge. It is looked for in ``OPENSKYDIVE_VOICE_MODEL`` or
``~/.cache/openskydive/voice/``; without it, or without sherpa-onnx, there is no spotter and every sentence goes
to the cloud model as before.
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Protocol

from .live_port import PAUSE, RESUME, STOP

log = logging.getLogger(__name__)

RATE = 16000
MODEL_DIR = "sherpa-onnx-x-asr-160ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05"

ZH = {
    PAUSE: ("停", "停下", "停一下", "停停", "停止", "暂停", "等等", "等一下", "等下", "别动", "稍等", "慢着"),
    RESUME: ("继续", "接着", "接着做", "继续做", "恢复"),
    STOP: ("取消", "取消任务", "停止任务", "不做", "别做"),  # "不做了": the 了 goes with the words around
}
EN = {
    PAUSE: ("stop", "stop it", "stop now", "wait", "wait a moment", "wait a second", "hold on", "hold it", "hang on",
            "pause", "stop for a moment", "one moment", "just a moment", "freeze"),
    RESUME: ("continue", "go on", "resume", "keep going", "carry on", "go ahead", "unpause"),
    STOP: ("cancel", "cancel it", "cancel the task", "stop the task", "abort", "end the task"),
}
# Said around a command without changing it: "好的，继续吧", "请停一下", "okay, stop".
ZH_AROUND = ("好的", "好吧", "好", "请", "那", "先", "吧", "啊", "呀", "了", "哦", "嗯", "呃", "就", "快")
EN_AROUND = frozenset({"ok", "okay", "please", "now", "uh", "um", "hey", "so", "just", "right", "and", "oh"})
# A sentence this short (Chinese characters, English words two each) may be a holding word misheard: "评了一下",
# "DON DON" for "停一下", "等等" on 2026-12-18.
SHORT_UNITS = 4
EN_HOLD_RATIO = 0.8  # a holding word may be heard a little wrong
EN_EXACT_RATIO = 0.92  # going on and cancelling: only the last letter or so ("stop the tas")

# The sounds of the holding words, tones aside, and characters a recognizer writes for them. Only these are
# compared by sound; every other character is compared as written.
SOUNDS = {
    "ting": "停听厅亭庭挺艇婷廷汀",
    "xia": "下吓夏虾瞎侠峡",
    "yi": "一以已依衣医亿意义易议",
    "zhi": "止只指直值至知之织治制纸志",
    "zan": "暂赞咱攒",
    "deng": "等登灯邓瞪蹬凳",
    "bie": "别憋瘪",
    "dong": "动东冬懂洞冻",
    "shao": "稍少烧勺绍",
    "man": "慢满曼漫蛮",
    "zhe": "着这者折哲",
}
_SOUND_OF = {ch: sound for sound, chars in SOUNDS.items() for ch in chars}
_HAN = re.compile(r"[㐀-鿿]")
_WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")


def _han(text: str) -> str:
    return "".join(_HAN.findall(unicodedata.normalize("NFKC", text)))


def _strip_zh(chars: str) -> str:
    changed = True
    while changed and chars:
        changed = False
        for word in ZH_AROUND:
            if chars.startswith(word) and len(chars) > len(word):
                chars, changed = chars[len(word):], True
            if chars.endswith(word) and len(chars) > len(word):
                chars, changed = chars[:-len(word)], True
    return chars


def _sound(chars: str) -> tuple[str, ...]:
    return tuple(_SOUND_OF.get(ch, ch) for ch in chars)


def _en_words(text: str) -> list[str]:
    return [w for w in _WORD.findall(unicodedata.normalize("NFKC", text).lower()) if w not in EN_AROUND]


def command_of(text: str) -> str | None:
    """PAUSE, RESUME or STOP when the whole sentence is one of the commands, else None."""
    han = _strip_zh(_han(text))
    if han:
        if _en_words(_HAN.sub(" ", text)):
            return None  # Chinese with English words in it: no command here
        for intent in (STOP, RESUME):
            if han in ZH[intent]:
                return intent
        if any(_sound(han) == _sound(word) for word in ZH[PAUSE]):
            return PAUSE
        return None
    said = " ".join(_en_words(text))
    if not said:
        return None
    best = {intent: max(difflib.SequenceMatcher(None, said, w).ratio() for w in words) for intent, words in EN.items()}
    for intent in (STOP, RESUME):
        if best[intent] >= EN_EXACT_RATIO and best[intent] >= best[PAUSE]:
            return intent
    return PAUSE if best[PAUSE] >= EN_HOLD_RATIO else None


def sounds_like_a_hold(text: str) -> bool:
    """Whether a sentence that is no command may still have been one, misheard: nothing heard, a few sounds only,
    or a holding word anywhere in it ("等一下换成第二个", "stop, I mean the other one")."""
    han, words = _strip_zh(_han(text)), _en_words(_HAN.sub(" ", text))
    if len(han) + 2 * len(words) <= SHORT_UNITS:
        return True
    sound = "|".join(_sound(han))
    if any("|".join(_sound(word)) in sound for word in ZH[PAUSE] if len(word) > 1) or "ting" in sound.split("|"):
        return True
    said = " ".join(words)
    return any(re.search(rf"\b{re.escape(w)}\b", said) for w in ("stop", "wait", "hold on", "hang on", "pause", "cancel"))


class Spotter(Protocol):
    """Writes down one sentence at a time, as it is spoken. 16 kHz 16-bit mono PCM."""

    def begin(self) -> None: ...
    def accept(self, pcm16: bytes) -> str: ...  # the text so far
    def finish(self) -> str: ...  # the whole sentence


class SherpaSpotter:
    """A sherpa-onnx streaming transducer, greedy search. ``lead_s`` of silence starts each sentence (a word said
    alone, "停", was written down as nothing a fifth of the time without it; with 0.5 s, 271 of 400 commands right
    instead of 243), and ``tail_s`` ends it so the model's right context reaches the last syllable. Both are decoded
    at once, not waited for."""

    def __init__(self, model_dir: Path, threads: int = 2, lead_s: float = 0.5, tail_s: float = 0.48):
        import numpy as np
        import sherpa_onnx

        def pick(stem: str) -> str:
            for pattern in (f"{stem}*.int8.onnx", f"{stem}*.onnx"):
                if found := sorted(model_dir.glob(pattern)):
                    return str(found[0])
            raise FileNotFoundError(stem)

        self._np = np
        self._r = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(model_dir / "tokens.txt"), encoder=pick("encoder"), decoder=pick("decoder"),
            joiner=pick("joiner"), num_threads=threads, sample_rate=RATE, decoding_method="greedy_search")
        self._lead = np.zeros(int(lead_s * RATE), np.float32)
        self._tail = np.zeros(int(tail_s * RATE), np.float32)
        self._s = None
        self._text = ""

    def begin(self) -> None:
        self._s, self._text = self._r.create_stream(), ""
        self._s.accept_waveform(RATE, self._lead)

    def _decode(self) -> str:
        decoded = False
        while self._r.is_ready(self._s):
            self._r.decode_stream(self._s)
            decoded = True
        if decoded:
            self._text = self._r.get_result(self._s).strip()
        return self._text

    def accept(self, pcm16: bytes) -> str:
        if self._s is None or not pcm16:
            return self._text
        self._s.accept_waveform(RATE, self._np.frombuffer(pcm16, self._np.int16).astype(self._np.float32) / 32768.0)
        return self._decode()

    def finish(self) -> str:
        if self._s is None:
            return ""
        self._s.accept_waveform(RATE, self._tail)
        self._s.input_finished()
        text = self._decode()
        self._s = None
        return text


def model_dir() -> Path | None:
    configured = os.environ.get("OPENSKYDIVE_VOICE_MODEL")
    path = Path(configured) if configured else Path.home() / ".cache" / "openskydive" / "voice" / MODEL_DIR
    return path if (path / "tokens.txt").is_file() else None


def available() -> bool:
    """Whether the spotter can be made here: the model on disk and sherpa-onnx and numpy installed. Cheap."""
    import importlib.util

    return model_dir() is not None and all(importlib.util.find_spec(name) for name in ("sherpa_onnx", "numpy"))


def default_spotter() -> Spotter | None:
    """The sherpa-onnx spotter when sherpa-onnx and the model are on this machine, else None. Slow (about a second):
    call it off the event loop."""
    path = model_dir()
    if path is None:
        return None
    try:
        return SherpaSpotter(path)
    except Exception as error:  # noqa: BLE001 - no spotter is a working state: the cloud model hears everything
        log.info("No local command spotter: %s", type(error).__name__)
        return None
