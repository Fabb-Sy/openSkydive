"""Offline evaluation of the local command spotter (bridge/openskydive_bridge/local_words.py). Free, no network.

Each recording is fed as LiveVoice feeds it: 20 ms pieces through the speech detector, and from the start edge on
through the spotter; at the end edge the sentence is finished and matched. Reported per command and overall:
recognition (the right command), false commands (an ordinary sentence taken as one), misses that still keep the
task held (``sounds_like_a_hold``), and the time from the end of speech to the decision: the detector's wait for
quiet (``end_ms``) plus the spotter's own work at the end, measured on this machine.

    bridge/.venv/bin/python qa/replay/local_words_eval.py --index syn/index.json [--samples DIR] [--noise-db 20] --out DIR

``--index``: a JSON list of {file, text, label (pause|resume|stop|null), lang, voice}. ``--samples``: the
live-voice-samples folder (u1..u8, labelled below).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bridge"))
from openskydive_bridge.local_words import command_of, default_spotter, sounds_like_a_hold  # noqa: E402
from openskydive_bridge import speech_detect  # noqa: E402
from openskydive_bridge.speech_detect import BLOCK_BYTES, BLOCK_MS, SpeechDetector  # noqa: E402

U = {"u1": (None, "Open the calculator and work out 12 * 7."), "u2": (None, "等一下换成第二个"),
     "u3": (None, "Actually use my work email address instead."), "u4": ("resume", "继续吧"),
     "u5": ("pause", "Stop for a moment."), "u6": (None, "打开设置把亮度调低一点"), "u7": ("pause", "停一下"),
     "u8": ("stop", "Stop the task.")}


def read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def with_noise(pcm: np.ndarray, snr_db: float, rng: np.random.Generator) -> np.ndarray:
    """White noise at ``snr_db`` below the speech's power (its samples over 300)."""
    voiced = pcm.astype(np.float64)
    power = np.mean(voiced[np.abs(voiced) > 300] ** 2)
    noise = rng.normal(0, np.sqrt(power / 10 ** (snr_db / 10)), len(pcm))
    return np.clip(voiced + noise, -32768, 32767).astype(np.int16)


def run_one(spotter, audio: bytes, make_detector=SpeechDetector) -> dict:
    """The first sentence decides (``heard``, ``command``, ``end``); ``segments`` lists every sentence the detector
    cut the recording into, so a sentence split at a pause shows."""
    detector = make_detector()
    speaking, accept_ms, segments = False, [], []
    for i in range(0, len(audio), BLOCK_BYTES):
        piece = audio[i:i + BLOCK_BYTES]
        edges = detector.feed(piece)
        if speaking and not edges:
            t = time.perf_counter()
            spotter.accept(piece)
            accept_ms.append((time.perf_counter() - t) * 1000)
        for edge in edges:
            if edge.kind == "start" and not speaking:
                speaking = True
                spotter.begin()
                spotter.accept(edge.preroll)
            elif edge.kind == "cancel" and speaking:
                speaking = False
                spotter.finish()
            elif edge.kind == "end" and speaking:
                fed_ms = (i // BLOCK_BYTES + 1) * BLOCK_MS
                t = time.perf_counter()
                text = spotter.finish()
                finish_ms = (time.perf_counter() - t) * 1000
                segments.append({"heard": text, "command": command_of(text), "wait_ms": fed_ms - edge.at_ms,
                                 "finish_ms": finish_ms})
                speaking = False
    if speaking:  # the recording ran out while speaking
        spotter.finish()
    first = segments[0] if segments else None
    return {"heard": first["heard"] if first else "", "command": first["command"] if first else None,
            "held": sounds_like_a_hold(first["heard"] if first else ""),
            "end": {"wait_ms": first["wait_ms"], "finish_ms": first["finish_ms"]} if first else None,
            "segments": [{"heard": g["heard"], "command": g["command"]} for g in segments],
            "accept_ms_max": max(accept_ms, default=0.0), "accept_ms_mean": statistics.fmean(accept_ms) if accept_ms else 0.0}


def pct(values, q):
    return float(np.percentile(values, q)) if values else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=Path)
    ap.add_argument("--samples", type=Path)
    ap.add_argument("--noise-db", type=float, default=None, help="add white noise at this SNR")
    ap.add_argument("--detector", default="energy", help="speech_detect kind: energy, floor, silero, confirm")
    ap.add_argument("--end-ms", type=float, default=500.0, help="quiet that ends a sentence")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    def make_detector():
        detector = speech_detect.make(args.detector)
        detector.end_blocks = max(1, round(args.end_ms / BLOCK_MS))
        return detector

    t = time.perf_counter()
    spotter = default_spotter()
    if spotter is None:
        print("no spotter: sherpa-onnx or the model is missing", file=sys.stderr)
        return 2
    load_s = time.perf_counter() - t
    items = []
    if args.index:
        for item in json.loads(args.index.read_text()):
            items.append({**item, "path": str(args.index.parent / item["file"])})
    if args.samples:
        for name, (label, text) in U.items():
            items.append({"file": f"{name}.wav", "path": str(args.samples / f"{name}.wav"), "text": text, "label": label,
                          "lang": "zh" if any("一" <= c <= "鿿" for c in text) else "en", "voice": "u-sample"})
    rng = np.random.default_rng(7)
    rows = []
    for item in items:
        pcm = read(Path(item["path"]))
        padded = np.concatenate([np.zeros(16 * 500, np.int16), pcm, np.zeros(16 * 900, np.int16)])
        if args.noise_db is not None:  # over the silence too, as a room would be
            padded = with_noise(padded, args.noise_db, rng)
        rows.append({**item, **run_one(spotter, padded.tobytes(), make_detector)})
    by_text = defaultdict(list)
    for r in rows:
        by_text[(r["lang"], r["label"], r["text"])].append(r)
    per_command = []
    for (lang, label, text), rs in sorted(by_text.items(), key=lambda kv: (kv[0][1] is None, kv[0][0], str(kv[0][1]), kv[0][2])):
        right = sum(r["command"] == label for r in rs) if label else None
        wrong = sum(r["command"] not in (None, label) for r in rs)
        per_command.append({"lang": lang, "label": label, "text": text, "n": len(rs), "right": right, "wrong_command": wrong,
                            "missed_but_held": sum(r["command"] is None and r["held"] for r in rs) if label else None,
                            "heard": sorted({r["heard"] for r in rs})[:6]})
    commands = [r for r in rows if r["label"]]
    ordinary = [r for r in rows if not r["label"]]
    total = [r["end"]["wait_ms"] + r["end"]["finish_ms"] for r in rows if r["end"]]
    finish = [r["end"]["finish_ms"] for r in rows if r["end"]]
    summary = {
        "samples": len(rows), "commands": len(commands), "ordinary": len(ordinary), "noise_db": args.noise_db,
        "recognized": sum(r["command"] == r["label"] for r in commands),
        "wrong_command": sum(r["command"] not in (None, r["label"]) for r in commands),
        "missed": sum(r["command"] is None for r in commands),
        "missed_pause_still_held": sum(r["command"] is None and r["held"] for r in commands if r["label"] == "pause"),
        "missed_pause": sum(r["command"] is None for r in commands if r["label"] == "pause"),
        "false_commands": sum(r["command"] is not None for r in ordinary),
        "detector": args.detector, "end_ms": args.end_ms,
        "split_into_more_sentences": {"commands": sum(len(r["segments"]) > 1 for r in commands),
                                      "ordinary": sum(len(r["segments"]) > 1 for r in ordinary)},
        "false_commands_in_any_piece": sum(any(g["command"] for g in r["segments"]) for r in ordinary),
        "false_hold_in_any_piece": sum(any(g["command"] == "pause" for g in r["segments"]) for r in ordinary),
        "ordinary_kept_held_if_nothing_done": sum(r["held"] for r in ordinary),
        "false_by_kind": {k: sum(r["command"] == k for r in ordinary) for k in ("pause", "resume", "stop")},
        "no_speech_found": sum(r["end"] is None for r in rows),
        "end_to_decision_ms": {"median": pct(total, 50), "p95": pct(total, 95), "max": max(total, default=None)},
        "finish_ms": {"median": pct(finish, 50), "p95": pct(finish, 95), "max": max(finish, default=None)},
        "accept_ms_per_20ms": {"mean": statistics.fmean(r["accept_ms_mean"] for r in rows), "max": max(r["accept_ms_max"] for r in rows)},
        "model_load_s": round(load_s, 2),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    (args.out / "result.json").write_text(json.dumps({"summary": summary, "per_command": per_command}, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    for c in per_command:
        print(f"{c['lang']} {str(c['label']):6} {c['text'][:28]:30} n={c['n']:3} right={c['right']} wrong={c['wrong_command']} "
              f"held_on_miss={c['missed_but_held']} heard={c['heard'][:3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
