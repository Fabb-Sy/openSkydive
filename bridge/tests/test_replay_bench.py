"""qa/replay: the clock rows read from a run log, and the replay bench end to end (no desktop, no driver, no model)."""

import importlib.util
import json
import math
import struct
import sys
import wave
from pathlib import Path

REPLAY = Path(__file__).resolve().parents[2] / "qa" / "replay"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"replay_{name}", REPLAY / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while the file runs
    sys.path.insert(0, str(REPLAY))
    spec.loader.exec_module(module)
    return module


clock_rows = _load("clock_rows")


def _spans(row, lane):
    return [(s.start, s.end, s.label) for s in row.lanes[lane]]


def test_model_and_tool_calls_become_spans_ending_where_their_line_was_written():
    row = clock_rows.row([
        {"event": "task_received", "t_ms": 0.0},
        {"event": "model_call_started", "t_ms": 10.0, "n": 1},
        {"event": "model_call_ended", "t_ms": 2210.0, "n": 1, "ms": 2200.0},
        {"event": "tool_call", "t_ms": 2700.0, "name": "computer_use", "ms": 450.0, "ok": True},
        {"event": "steered", "t_ms": 2500.0, "text_len": 12},
    ])
    assert _spans(row, "model") == [(10.0, 2210.0, "#1")]
    assert _spans(row, "tools") == [(2250.0, 2700.0, "computer_use")]
    assert _spans(row, "control") == [(2500.0, None, "steer")]
    assert row.end_ms == 2700.0


def test_a_cycle_starts_where_the_cycle_before_it_was_logged():
    """watch_area._tell writes a cycle's line as the next cycle begins: that line's t_ms is the next one's start."""
    row = clock_rows.row([
        {"event": "watch_cycle", "t_ms": 1300.0, "n": 1,
         "at": {"looked": 20.0, "checked": 22.0, "model": 300.0, "matched": 302.0, "sent": 380.0, "clicked": 400.0}},
        {"event": "watch_cycle", "t_ms": 1750.0, "n": 2, "at": {"looked": 15.0, "checked": 16.0, "model": 290.0}},
    ])
    assert _spans(row, "look") == [(900.0, 920.0, "#1"), (1300.0, 1315.0, "#2")]
    assert _spans(row, "think") == [(922.0, 1200.0, "#1"), (1316.0, 1590.0, "#2")]
    assert _spans(row, "act") == [(1202.0, 1300.0, "#1")]
    assert _spans(row, "clicks") == [(1300.0, None, "#1")]  # the second cycle sent nothing (a miss)


def test_the_text_row_draws_spans_and_moments_and_leaves_empty_lanes_out():
    row = clock_rows.row([{"event": "speech", "t_ms": 0.0, "start_ms": 100.0, "end_ms": 300.0},
                          {"event": "signal", "t_ms": 160.0, "action": "pause"}])
    drawn = clock_rows.text(row, ms_per_char=50)
    lanes = {line.split()[0]: line for line in drawn.splitlines()[1:-1]}
    assert set(lanes) == {"voice", "control"}
    assert lanes["voice"][8:].rstrip() == "  █████"
    assert lanes["control"][8:].rstrip() == "   |"
    assert clock_rows.svg(row).startswith("<svg")


def _wav(path: Path, parts):
    """parts: (seconds, amplitude 0..1) in turn, a 300 Hz tone, 16 kHz mono 16-bit."""
    frames = bytearray()
    t = 0
    for seconds, amplitude in parts:
        for _ in range(int(seconds * 16000)):
            frames += struct.pack("<h", int(amplitude * 32767 * math.sin(2 * math.pi * 300 * t / 16000)))
            t += 1
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(bytes(frames))


def test_the_loudness_stand_in_finds_where_speech_starts_and_ends(tmp_path):
    bench = _load("bench")
    path = tmp_path / "voice.wav"
    _wav(path, [(1.0, 0.0), (0.6, 0.5), (1.0, 0.0), (0.04, 0.5), (0.5, 0.0)])  # a word, then a click too short
    assert bench.onset(path) == [(1000.0, 1600.0)]


def test_the_bench_pauses_the_loop_at_the_voice_and_writes_its_record(tmp_path):
    bench = _load("bench")
    voice = tmp_path / "voice.wav"
    _wav(voice, [(1.2, 0.0), (0.8, 0.5), (0.5, 0.0)])
    out = tmp_path / "run"
    result = bench.main(["--seconds", "4", "--audio", str(voice), "--out", str(out)])
    assert result["clicks"] > 3 and result["wrong"] == 0
    assert result["ended"] == "paused"  # the arbiter's pause, from the voice, ended the loop
    assert result["voice"]["clicks_sent_after_pause"] <= 1  # at most the one already past its last check
    assert 1.2 <= result["voice"]["pause_sent_s"] < 1.6  # speech at 1.2 s, noticed after three 20 ms blocks
    saved = json.loads((out / "result.json").read_text())
    assert saved["binding"]["locator"].startswith("stand-in") and "commit" in saved["binding"]
    lines = [json.loads(line) for line in (out / "run.jsonl").read_text().splitlines()]
    events = {line["event"] for line in lines}
    assert {"speech", "signal", "watch_cycle", "target", "run_ended"} <= events
    assert all("text" not in line and "title" not in line for line in lines)  # timings only, as run_log promises
    assert (out / "clock.svg").read_text().startswith("<svg")
