import json

import pytest

from openskydive import telemetry
from openskydive.telemetry import STAGES, TOTAL, CycleTimer


def fake_clock(*ns):
    it = iter(ns)
    return lambda: next(it)


def test_full_cycle_durations():
    t = CycleTimer(cycle=1, clock=fake_clock(0, 10_000_000, 25_000_000, 26_000_000, 130_000_000))
    for s in STAGES:
        t.mark(s)
    d = t.durations_ms()
    assert d == {
        "frame_captured->frame_received": 10.0,
        "frame_received->decision_made": 15.0,
        "decision_made->action_sent": 1.0,
        "action_sent->action_acked": 104.0,
        TOTAL: 130.0,
    }
    assert list(d) == list(telemetry.DURATION_KEYS)


def test_missing_stage_gives_none_for_adjacent_spans():
    t = CycleTimer(cycle=2)
    t.mark("frame_captured", 0)
    t.mark("frame_received", 5_000_000)
    t.mark("action_sent", 20_000_000)
    t.mark("action_acked", 30_000_000)  # decision_made missing
    d = t.durations_ms()
    assert d["frame_captured->frame_received"] == 5.0
    assert d["frame_received->decision_made"] is None
    assert d["decision_made->action_sent"] is None
    assert d["action_sent->action_acked"] == 10.0
    assert d[TOTAL] == 30.0
    assert t.record()["missing"] == ["decision_made"]


def test_missing_endpoint_gives_no_total():
    t = CycleTimer()
    t.mark("frame_captured", 0)
    t.mark("frame_received", 1_000_000)
    assert t.durations_ms()[TOTAL] is None


def test_rejects_unknown_and_repeated_stage():
    t = CycleTimer()
    with pytest.raises(ValueError):
        t.mark("bogus")
    t.mark("frame_captured")
    with pytest.raises(ValueError):
        t.mark("frame_captured")


def test_default_clock_is_monotonic():
    t = CycleTimer()
    for s in STAGES:
        t.mark(s)
    assert all(v is not None and v >= 0 for v in t.durations_ms().values())


def test_jsonl_roundtrip_and_summary(tmp_path):
    path = tmp_path / "cycles.jsonl"
    for i, total_ms in enumerate([100, 200, 300, 400]):
        t = CycleTimer(cycle=i)
        t.mark("frame_captured", 0)
        t.mark("frame_received", 10_000_000)
        t.mark("decision_made", 20_000_000)
        t.mark("action_sent", 30_000_000)
        t.mark("action_acked", total_ms * 1_000_000)
        t.append_to(path)
    # a cycle with a missing stage
    t = CycleTimer(cycle=99)
    t.mark("frame_captured", 0)
    t.mark("frame_received", 50_000_000)
    t.append_to(path)

    lines = path.read_text().splitlines()
    assert len(lines) == 5
    assert json.loads(lines[-1])["cycle"] == 99

    s = telemetry.summarize(lines)
    cap = s["frame_captured->frame_received"]
    assert cap["count"] == 5
    assert cap["mean"] == 18.0
    assert cap["median"] == 10.0
    assert cap["p95"] == 50.0
    assert cap["max"] == 50.0
    tot = s[TOTAL]
    assert tot == {"count": 4, "mean": 250.0, "median": 250.0, "p95": 400.0, "max": 400.0}
    assert s["frame_received->decision_made"]["count"] == 4

    text = telemetry.format_summary(s)
    assert "total" in text and "400.0" in text


def test_summary_of_empty_file():
    s = telemetry.summarize([])
    assert all(v["count"] == 0 and v["mean"] is None for v in s.values())
    assert "-" in telemetry.format_summary(s)
