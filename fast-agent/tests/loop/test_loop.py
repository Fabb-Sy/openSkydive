"""The loop end to end against a fake screen and page, with the test-only scripted engine."""

from __future__ import annotations

import threading
import time

import numpy as np

from openskydive.executor import Executor, Rules
from openskydive.loop import ClickLoop, cycle_records

from .standin import FakePage, FakeScreen, ScriptedEngine, brightest_cell_centre

REGION = (100.0, 100.0, 64.0, 64.0)


def run_loop(engine, page_or_driver, screen, seconds, rules=None, **kw):
    ex = Executor(page_or_driver, rules or Rules(region=REGION, time_limit_s=30, max_rate_hz=100, min_confidence=0.5)).start()
    loop = ClickLoop(screen, engine, ex, "click the lit cell", **kw).start()
    time.sleep(seconds)
    ex.stop("test_done")
    ex.wait(2)
    loop.stop()
    loop.join(2)
    return ex, loop


def test_each_target_clicked_once_when_redraw_lands_before_ack():
    # The page redraws 20 ms after mouse-down, 30 ms before the click is acknowledged: the frame
    # with the new target arrives while the click is in flight. The loop must neither re-click the
    # old target nor wait forever for a frame after the ack.
    screen = FakeScreen()
    page = FakePage(screen, click_s=0.08, down_s=0.03, redraw_s=0.02)
    eng = ScriptedEngine(brightest_cell_centre, delay_s=0.02)
    ex, loop = run_loop(eng, page, screen, 1.5)
    assert page.misses == 0, page.log
    assert page.hits >= 6
    reasons = {c.reason for c in loop.report.cycles}
    assert "settled" in reasons  # the in-flight frame was used once the screen was still
    assert ex.dropped.get("frame_before_last_click", 0) == 0


def test_each_target_clicked_once_when_redraw_lands_after_ack():
    screen = FakeScreen()
    page = FakePage(screen, click_s=0.05, down_s=0.04, redraw_s=0.025)  # redraw 15 ms after ack
    ex, loop = run_loop(ScriptedEngine(brightest_cell_centre, delay_s=0.02), page, screen, 1.5)
    assert page.misses == 0, page.log
    assert page.hits >= 6


def test_slow_engine_always_gets_newest_frame_and_skips_are_counted():
    screen = FakeScreen()
    stop = threading.Event()

    def animate():  # something that changes 200 times a second (a spinner, a counter)
        i = 0
        while not stop.is_set():
            screen.pixels[0, 0, 1] = i % 256
            screen.show()
            i += 1
            time.sleep(0.005)

    seen = []
    eng = ScriptedEngine(lambda px: (seen.append(int(px[0, 0, 1])) or (10.0, 10.0, 0.1)), delay_s=0.1)
    t = threading.Thread(target=animate)
    t.start()
    try:
        ex, loop = run_loop(eng, FakePage(FakeScreen()), screen, 1.0)
    finally:
        stop.set()
        t.join()
    cyc = loop.report.cycles
    assert 6 <= len(cyc) <= 11  # one decision per engine time, no backlog
    assert sum(len(c.skipped) for c in cyc) > 50
    assert loop.report.frames_read > 100


def test_low_confidence_is_dropped_and_not_asked_again_until_retry():
    screen = FakeScreen()
    page = FakePage(screen)
    eng = ScriptedEngine(lambda px: brightest_cell_centre(px, conf=0.2))
    ex, loop = run_loop(eng, page, screen, 0.9, retry_s=0.3)
    assert page.hits == page.misses == 0
    assert ex.dropped["low_confidence"] == len(loop.report.cycles)
    assert 2 <= len(loop.report.cycles) <= 4  # first frame, then one retry per 0.3 s
    assert [c.reason for c in loop.report.cycles][:2] == ["changed", "retry"]


def test_stop_is_not_blocked_by_a_running_engine():
    screen = FakeScreen()
    page = FakePage(screen)
    block = threading.Event()
    eng = ScriptedEngine(brightest_cell_centre, block=block)
    ex = Executor(page, Rules(region=REGION, time_limit_s=30, max_rate_hz=100)).start()
    loop = ClickLoop(screen, eng, ex, "x").start()
    time.sleep(0.1)
    assert eng.calls == 1
    t0 = time.monotonic()
    ex.stop("user_input")
    loop._threads[0].join(1)  # intake
    assert not loop._threads[0].is_alive() and time.monotonic() - t0 < 0.2
    block.set()
    loop.join(2)
    assert page.hits + page.misses == 0  # the late answer is dropped (stale epoch / not running)
    assert loop.report.cycles[-1].verdict.startswith("dropped:")


def test_cycle_records_join_clicks_and_mousedowns():
    screen = FakeScreen()
    page = FakePage(screen)
    ex, loop = run_loop(ScriptedEngine(brightest_cell_centre, delay_s=0.01), page, screen, 0.6)
    recs = cycle_records(loop.report.cycles, ex.sent, [s["sent_ns"] + 1000 for s in ex.sent])
    clicked = [r for r in recs if r["clicked"]]
    assert len(clicked) == len(ex.sent) == page.hits
    for r in clicked:
        assert r["missing"] == []
        assert r["durations_ms"]["action_sent->mousedown"] == 0.001
        assert r["durations_ms"]["engine_start->decision_made"] >= 10
    assert np.isclose(sum(1 for r in recs if not r["clicked"]), len(recs) - len(clicked))


def test_loop_with_union_crop_keeps_clicking_targets():
    from openskydive.loop.crop import CropPolicy

    screen = FakeScreen(w=256, h=256, region=(100.0, 100.0, 256.0, 256.0))
    page = FakePage(screen, grid=4)
    eng = ScriptedEngine(brightest_cell_centre, delay_s=0.01)
    ex, loop = run_loop(eng, page, screen, 1.2, rules=Rules(region=(100.0, 100.0, 256.0, 256.0), time_limit_s=30,
                                                         max_rate_hz=100, min_confidence=0),
                        crop=CropPolicy("union", margin=8, min_side=64, multiple=16))
    assert loop.error is None, loop.error
    assert page.misses == 0 and page.hits >= 5
    paths = [c.crop["path"] for c in loop.report.cycles if c.crop]
    assert paths[0] == "full_no_reference" and "crop" in paths


def test_miss_is_retried_while_identical_frames_keep_arriving():
    # Live 2026-12-15: after a miss the canvas stayed the same, but identical frames kept arriving
    # (an animation elsewhere on the display); the loop waited 39 s instead of retrying after 1 s.
    screen = FakeScreen()
    page = FakePage(screen)
    stop = threading.Event()

    def same_frames():
        while not stop.is_set():
            screen.show()  # same pixels, new sequence number
            time.sleep(0.017)

    answers = iter([(0.5, 0.5, 0.9)] + [None] * 1000)  # first answer misses (top-left cell is not lit)

    def answer(px):
        a = next(answers)
        return a if a is not None else brightest_cell_centre(px)

    page.target = 5
    page._draw()
    t = threading.Thread(target=same_frames)
    t.start()
    try:
        ex, loop = run_loop(ScriptedEngine(answer), page, screen, 1.6, retry_s=0.5)
    finally:
        stop.set()
        t.join()
    assert page.misses == 1 and page.hits >= 1
    assert "relook" in [c.reason for c in loop.report.cycles]


def test_a_repeated_failing_answer_is_not_clicked_again():
    # Live 2026-12-15 (cycles 111-114): a click on a cell edge missed, nothing changed, and the
    # deterministic model gave the identical point every retry. That point must be clicked once.
    screen = FakeScreen()
    page = FakePage(screen)
    page.target = 5
    page._draw()
    eng = ScriptedEngine(lambda px: (0.5, 0.5, 0.9))  # always the top-left cell: a miss
    ex, loop = run_loop(eng, page, screen, 1.0, retry_s=0.3)
    assert page.misses == 1 and len(d := [c for c in loop.report.cycles if c.verdict == "repeat_suppressed"]) >= 2
    assert all(c.reason in ("relook", "retry") for c in d)


def test_a_miss_is_corrected_by_a_different_look_within_one_engine_call():
    # A wide frame: the full view leads the engine to a wrong point, a native crop around it does not.
    region = (100.0, 100.0, 640.0, 640.0)
    screen = FakeScreen(640, 640, region=region)
    page = FakePage(screen, click_s=0.05, down_s=0.02)
    page.target = 0  # lit cell: x, y in [0, 160)
    page._draw()

    def answer(px):
        if px.shape[1] == 640:  # the full frame: off the lit cell (it ends at 160)
            return (165.0, 80.0, 0.9)
        return brightest_cell_centre(px)

    eng = ScriptedEngine(answer, delay_s=0.05)
    rules = Rules(region=region, time_limit_s=30, max_rate_hz=100, min_confidence=0.5)
    ex, loop = run_loop(eng, page, screen, 0.6, rules=rules, retry_s=5.0)
    assert page.log[0][0] == "miss" and page.log[1][0] == "hit", page.log
    miss, hit = ex.sent[0], ex.sent[1]
    # settle (45 ms) + capture latency (40 ms) + one engine call (50 ms) + margin; not retry_s (5 s)
    assert (hit["sent_ns"] - miss["acked_ns"]) / 1e6 < 250
    assert [c.reason for c in loop.report.cycles][:2] == ["changed", "relook"]
    # Live 2026-12-15 (cycle 113): a further look started before the corrected click was even sent.
    assert ex.dropped.get("frame_before_last_click", 0) == 0
    assert loop.report.cycles[2].reason != "relook"  # the corrected click changed the screen first
