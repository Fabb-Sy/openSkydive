"""Executor rules with the driver faked at its one-method seam (no desktop access)."""

from __future__ import annotations

import json
import threading
import time

import pytest

from openskydive.executor import Executor, Proposal, Rules
from openskydive.executor.scripted import proposal_at, run_script
from openskydive.streams import now_ns

REGION = (100.0, 200.0, 400.0, 300.0)


class FakeDriver:
    """Records clicks; each click blocks for ``delay`` s, or until ``gate`` is set."""

    def __init__(self, delay: float = 0.0, gate: threading.Event | None = None, fail: bool = False):
        self.delay, self.gate, self.fail = delay, gate, fail
        self.clicks: list[tuple[float, float]] = []
        self.started = threading.Event()
        self.concurrent = 0
        self.max_concurrent = 0

    def click(self, x: float, y: float) -> None:
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        self.started.set()
        try:
            if self.gate is not None:
                assert self.gate.wait(5)
            if self.delay:
                time.sleep(self.delay)
            if self.fail:
                raise RuntimeError("busy")
            self.clicks.append((x, y))
        finally:
            self.concurrent -= 1


def prop(x=150.0, y=250.0, ex=None, conf=1.0, seq=0, **kw) -> Proposal:
    p = proposal_at(x, y, REGION, ex.epoch if ex else 0, seq, conf)
    return Proposal(**{**p.__dict__, **kw})


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.001)
    return False


def make(driver=None, **rules):
    r = Rules(region=REGION, **{"time_limit_s": 10.0, "max_rate_hz": 1000.0, "min_confidence": 0.5, **rules})
    return Executor(driver or FakeDriver(), r).start()


# -- coordinate conversion ---------------------------------------------------------------

def test_pixel_to_point_uses_frame_region_and_scale():
    p = Proposal(px=40, py=10, confidence=1, frame_seq=7, epoch=0, region=(1710.0, 0.0, 640.0, 480.0), scale=(2.0, 2.0))
    assert p.point() == (1730.25, 5.25)


def test_scripted_proposal_maps_back_within_half_a_pixel():
    for x, y in [(100.0, 200.0), (333.3, 444.4), (499.9, 499.9)]:
        px, py = proposal_at(x, y, REGION, 0, 0).point()
        assert abs(px - x) <= 0.5 and abs(py - y) <= 0.5


def test_click_goes_to_converted_point():
    d = FakeDriver()
    ex = make(d)
    p = Proposal(px=10, py=20, confidence=0.9, frame_seq=3, epoch=ex.epoch, region=REGION, scale=(2.0, 2.0))
    assert ex.propose(p) == "pending"
    assert wait_for(lambda: d.clicks)
    assert d.clicks == [(100.0 + 10.5 / 2, 200.0 + 20.5 / 2)]
    ex.stop()


# -- in-flight handling --------------------------------------------------------------------

def test_newest_proposal_wins_while_click_in_flight():
    gate = threading.Event()
    d = FakeDriver(gate=gate)
    ex = make(d)
    ex.propose(prop(110, 210, ex, seq=0))
    assert d.started.wait(1)
    # Three proposals arrive while the first click is in flight: only the last is sent.
    for i, x in enumerate((120, 130, 140)):
        assert ex.propose(prop(x, 210, ex, seq=i + 1)) == "pending"
    gate.set()
    assert wait_for(lambda: len(d.clicks) == 2)
    time.sleep(0.05)
    assert [round(c[0]) for c in d.clicks] == [110, 140]
    assert ex.dropped["superseded"] == 2
    assert d.max_concurrent == 1
    ex.stop()


def test_frame_from_before_last_ack_is_dropped():
    d = FakeDriver(delay=0.02)
    ex = make(d)
    t_before = now_ns()
    ex.propose(prop(110, 210, ex, arrival_ns=t_before))
    assert wait_for(lambda: len(d.clicks) == 1 and ex.last_acked_ns is not None)
    # A frame that arrived before that click was acknowledged cannot show its effect.
    assert ex.propose(prop(120, 210, ex, arrival_ns=t_before + 1)) == "pending"
    assert wait_for(lambda: ex.dropped["frame_before_last_click"] == 1)
    assert ex.propose(prop(130, 210, ex, arrival_ns=now_ns())) == "pending"
    assert wait_for(lambda: len(d.clicks) == 2)
    assert round(d.clicks[1][0]) == 130
    ex.stop()


# -- rules ---------------------------------------------------------------------------------

def test_region_violation_stops_without_clicking():
    d = FakeDriver()
    ex = make(d)
    assert ex.propose(prop(600, 250, ex)) == "dropped:region_violation"
    rep = ex.wait(1)
    assert rep.reason == "region_violation" and rep.clicks_sent == 0
    assert d.clicks == [] and not ex.running


def test_region_edges():
    r = Rules(region=REGION)
    assert r.contains(100, 200) and r.contains(499.9, 499.9)
    assert not r.contains(500, 300) and not r.contains(300, 500) and not r.contains(99.9, 300)


def test_low_confidence_is_dropped_and_run_continues():
    d = FakeDriver()
    ex = make(d, min_confidence=0.8)
    assert ex.propose(prop(ex=ex, conf=0.79)) == "dropped:low_confidence"
    assert ex.running
    assert ex.propose(prop(ex=ex, conf=0.8)) == "pending"
    assert wait_for(lambda: len(d.clicks) == 1)
    ex.stop()


def test_time_limit_stops_run_even_without_proposals():
    ex = make(time_limit_s=0.05)
    rep = ex.wait(1)
    assert rep is not None and rep.reason == "time_limit"
    assert ex.propose(prop(ex=ex)).startswith("dropped:")


def test_time_limit_blocks_a_click_waiting_for_rate():
    d = FakeDriver()
    ex = make(d, time_limit_s=0.1, max_rate_hz=2)  # 500 ms between clicks
    ex.propose(prop(ex=ex))
    assert wait_for(lambda: len(d.clicks) == 1)
    ex.propose(prop(ex=ex))  # would be due at 500 ms, after the limit
    rep = ex.wait(1)
    assert rep.reason == "time_limit" and len(d.clicks) == 1
    assert rep.dropped.get("discarded_on_stop") == 1


def test_max_rate_spaces_clicks():
    d = FakeDriver()
    ex = make(d, max_rate_hz=20)  # >= 50 ms apart
    for i in range(5):
        ex.propose(prop(110 + i, 210, ex, seq=i))
        assert wait_for(lambda: len(d.clicks) == i + 1, 1)
    ex.stop()
    sent = [c["sent_ns"] for c in ex.sent]
    gaps = [(b - a) / 1e6 for a, b in zip(sent, sent[1:])]
    assert min(gaps) >= 49.9


def test_driver_error_stops_run():
    ex = make(FakeDriver(fail=True))
    ex.propose(prop(ex=ex))
    rep = ex.wait(1)
    assert rep.reason == "driver_error" and "busy" in rep.detail and rep.clicks_sent == 0


# -- epoch -----------------------------------------------------------------------------------

def test_stop_bumps_epoch_and_discards_pending_and_old_proposals():
    gate = threading.Event()
    d = FakeDriver(gate=gate)
    ex = make(d)
    old = ex.epoch
    ex.propose(prop(110, 210, ex))
    assert d.started.wait(1)
    ex.propose(prop(120, 210, ex))  # pending behind the in-flight click
    rep = ex.stop("requested")
    assert rep.epoch == old + 1 == ex.epoch
    gate.set()
    ex.wait(1)
    assert [round(c[0]) for c in d.clicks] == [110]  # the in-flight click finishes, nothing after
    assert rep.click_in_flight_at_stop and rep.clicks_sent == 1
    assert rep.dropped["discarded_on_stop"] == 1
    # A new run: proposals tagged with the old epoch are discarded, current ones go through.
    ex.start()
    assert ex.propose(prop(130, 210, epoch=old)) == "dropped:stale_epoch"
    assert ex.propose(prop(140, 210, ex)) == "pending"
    assert wait_for(lambda: len(d.clicks) == 2)
    ex.stop()


def test_stop_is_idempotent_first_reason_wins():
    ex = make()
    ex.stop("user_input", "mouse_moved", trigger_ns=5)
    rep = ex.stop("requested")
    assert rep.reason == "user_input" and rep.trigger_ns == 5 and ex.epoch == 1


def test_report_has_last_proposal_and_counts():
    d = FakeDriver()
    ex = make(d)
    run_script(ex, [(110, 210), (120, 220)], gap_s=0)
    p = prop(130, 230, ex, seq=9, conf=0.1)
    ex.propose(p)
    rep = ex.stop()
    assert rep.clicks_sent == 2 and rep.last_proposal["frame_seq"] == 9
    assert rep.dropped == {"low_confidence": 1}
    json.dumps(rep.to_dict())


def test_telemetry_lines(tmp_path):
    path = tmp_path / "cycles.jsonl"
    d = FakeDriver(delay=0.005)
    ex = Executor(d, Rules(region=REGION, max_rate_hz=1000), telemetry_path=path).start()
    run_script(ex, [(110, 210), (120, 220), (130, 230)], gap_s=0)
    ex.stop()
    ex.wait(1)
    recs = [json.loads(l) for l in path.read_text().splitlines()]
    assert len(recs) == 3
    for r in recs:
        assert r["durations_ms"]["action_sent->action_acked"] >= 5
        assert r["durations_ms"]["decision_made->action_sent"] >= 0
        assert r["ok"] is True


def test_scripted_proposer_stops_when_executor_stops():
    ex = make(time_limit_s=0.05)
    v = run_script(ex, [(110, 210)] * 1000, gap_s=0.01)
    assert len(v) < 1000 and not ex.running


def test_region_violation_counted_in_report():
    ex = make()
    ex.propose(prop(600, 250, ex))
    assert ex.wait(1).dropped == {"region_violation": 1}


def test_cli_dry_run(capsys, tmp_path):
    from openskydive.cli import main

    tel = tmp_path / "t.jsonl"
    assert main(["executor", "dry-run", "--count", "3", "--click-ms", "1", "--max-rate", "1000",
                 "--telemetry", str(tel)]) == 0
    out = capsys.readouterr().out
    assert out.count("  click (") == 3 and '"reason": "script_finished"' in out
    assert len(tel.read_text().splitlines()) == 3
