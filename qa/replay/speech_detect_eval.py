"""Offline evaluation of the speech onset detector in noise (bridge/openskydive_bridge/speech_detect.py). Free.

Builds continuous 16 kHz streams: a noise bed the whole time, sentences laid on it at known times, and a stretch of
noise alone. Each detector is fed 20 ms at a time, as LiveVoice feeds it, and judged on:

* **missed**: a sentence that starts while the detector is not already holding and gets no start within 500 ms;
* **latency**: true onset (first sample of the sentence above -40 dBFS before the noise) to the start edge;
* **false stops a minute**: start edges in the noise-alone stretch;
* **held share**: the share of the noise-alone stretch the detector says someone speaks (a stuck detector holds
  the hands for good: voice is then useless, though safe).

Noise is made here, so it is named exactly: white, pink (1/f), brown (1/f², a fan or air conditioning rumble), babble
(four other synthetic voices talking at once) and clicks (keyboard-like bursts, 8 a second). SNR is the sentence's
RMS over its loud part against the noise's RMS. The noise-alone stretch starts with 5 s of silence, then the noise
comes on, as a fan switched on would.

    bridge/.venv/bin/python qa/replay/speech_detect_eval.py --index syn/index.json --out DIR [--detectors energy,silero]
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import wave
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bridge"))
from openskydive_bridge import speech_detect  # noqa: E402

RATE = 16000
SPEECH_DBFS = -20.0  # a sentence's RMS over its loud part
NOISES = ("white", "pink", "brown", "babble", "clicks")
SNRS = (None, 30, 20, 10, 5, 0)  # None: silence
NOISE_ALONE_S = 60.0


def read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float64)


def loud_rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x[np.abs(x) > 300] ** 2)))


def coloured(n: int, power: float, rng) -> np.ndarray:
    spectrum = np.fft.rfft(rng.normal(0, 1, n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    f[0] = f[1]
    x = np.fft.irfft(spectrum / f ** (power / 2), n)
    return x / np.sqrt(np.mean(x ** 2))


def noise(kind: str, n: int, rng, others: list[np.ndarray]) -> np.ndarray:
    if kind == "white":
        x = rng.normal(0, 1, n)
    elif kind == "pink":
        x = coloured(n, 1, rng)
    elif kind == "brown":
        x = coloured(n, 2, rng)
    elif kind == "babble":
        x = np.zeros(n)
        for _ in range(4):
            pos = 0
            while pos < n:
                s = others[rng.integers(len(others))]
                s = s / loud_rms(s)
                take = min(len(s), n - pos)
                x[pos:pos + take] += s[:take]
                pos += take + int(rng.uniform(0.05, 0.4) * RATE)
    elif kind == "clicks":
        x = rng.normal(0, 0.02, n)
        burst = np.exp(-np.arange(int(0.006 * RATE)) / (0.0015 * RATE))
        for at in np.cumsum(rng.exponential(RATE / 8, int(n / RATE * 12))).astype(int):
            if at + len(burst) < n:
                x[at:at + len(burst)] += rng.normal(0, 1, len(burst)) * burst * rng.uniform(0.5, 1.5)
    else:
        raise ValueError(kind)
    return x / np.sqrt(np.mean(x ** 2))


def build(kind: str, snr: float | None, sentences: list[np.ndarray], others, rng):
    """(audio int16, [true onsets in samples], noise-alone (start, end) in samples)."""
    speech_rms = 32768 * 10 ** (SPEECH_DBFS / 20)
    parts, onsets, pos = [np.zeros(int(1.0 * RATE))], [], int(1.0 * RATE)
    for s in sentences:
        s = s / loud_rms(s) * speech_rms
        first = int(np.argmax(np.abs(s) > 10 ** (-40 / 20) * 32768))
        onsets.append(pos + first)
        gap = np.zeros(int(rng.uniform(1.5, 3.5) * RATE))
        parts += [s, gap]
        pos += len(s) + len(gap)
    lead = np.zeros(int(5.0 * RATE))
    alone_from = pos + len(lead)
    parts += [lead, np.zeros(int(NOISE_ALONE_S * RATE))]
    audio = np.concatenate(parts)
    if snr is not None:
        bed = noise(kind, len(audio), rng, others) * speech_rms / 10 ** (snr / 20)
        bed[alone_from - len(lead):alone_from] = 0  # silence, then the noise comes on
        audio = audio + bed
    return np.clip(audio, -32768, 32767).astype(np.int16), onsets, (alone_from, len(audio))


def judge(make, audio: np.ndarray, onsets: list[int], alone: tuple[int, int]) -> dict:
    detector = make()
    block = speech_detect.BLOCK_BYTES // 2
    starts, cancels, speaking = [], [], np.zeros(len(audio) // block, bool)
    raw = audio.tobytes()
    for i in range(len(speaking)):
        for edge in detector.feed(raw[i * block * 2:(i + 1) * block * 2]):
            if edge.kind == "start":
                starts.append((i + 1) * block)  # when it is known: the end of the block that told it
            elif edge.kind == "cancel":
                cancels.append((i + 1) * block)
        speaking[i] = detector.speaking
    missed = covered = taken_back = 0
    latency = []
    for on in onsets:
        b = on // block
        if b > 0 and speaking[b - 1]:
            covered += 1
            continue
        hit = [s for s in starts if on - block <= s <= on + RATE // 2]
        if hit:
            latency.append((hit[0] - on) / RATE * 1000)
            if any(hit[0] < c <= on + RATE for c in cancels):  # held, then let go while the user still spoke
                taken_back += 1
        else:
            missed += 1
    a0, a1 = alone[0] // block, alone[1] // block
    false = [s for s in starts if alone[0] <= s < alone[1]]
    return {"sentences": len(onsets), "missed": missed, "already_held": covered, "taken_back": taken_back,
            "latency_ms_median": statistics.median(latency) if latency else None,
            "latency_ms_p95": float(np.percentile(latency, 95)) if latency else None,
            "false_per_min": len(false) / ((alone[1] - alone[0]) / RATE / 60),
            "false_taken_back_per_min": len([c for c in cancels if alone[0] <= c < alone[1]]) / ((alone[1] - alone[0]) / RATE / 60),
            "held_share_alone": float(speaking[a0:a1].mean())}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=Path, required=True)
    ap.add_argument("--detectors", default=",".join(speech_detect.KINDS))
    ap.add_argument("--sentences", type=int, default=40)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    items = json.loads(args.index.read_text())
    rng = np.random.default_rng(11)
    picked = [items[i] for i in rng.choice(len(items), args.sentences, replace=False)]
    sentences = [read(args.index.parent / it["file"]) for it in picked]
    others = [read(args.index.parent / it["file"]) for it in items if it["label"] is None and it not in picked][:60]
    rows = []
    for kind in NOISES:
        for snr in SNRS:
            if snr is None and kind != NOISES[0]:
                continue
            audio, onsets, alone = build(kind, snr, sentences, others, np.random.default_rng(zlib.crc32(f"{kind}{snr}".encode())))
            for name in args.detectors.split(","):
                row = {"noise": kind if snr is not None else "silence", "snr_db": snr, "detector": name,
                       **judge(lambda: speech_detect.make(name), audio, onsets, alone)}
                rows.append(row)
                print(json.dumps(row), flush=True)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "rows.json").write_text(json.dumps({"sentences": [it["file"] for it in picked], "rows": rows}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
