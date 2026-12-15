"""The shared-memory latest-frame slot, exercised through the helper's synthetic source.

The synthetic source uses the same slot, protocol and lifecycle as live capture but
fills each frame with the low byte of its sequence number; it needs no Screen Recording.
"""

import subprocess
import time

import pytest

from openskydive.streams import ScreenCaptureError, ScreenStream


def test_latest_is_newest_and_stale_frames_are_dropped(helper):
    with ScreenStream(synthetic=(64, 48), fps=500, helper=helper) as s:
        assert s.width == 64 and s.height == 48 and s.scale == (1.0, 1.0)
        first = s.wait_newer(0, timeout=2)
        time.sleep(0.3)  # do not read: ~150 frames go by
        f = s.latest()
        assert f.seq >= first.seq + 50
        assert (f.pixels[..., 0] == f.seq & 0xFF).all()  # pixels belong to that seq
        # The next wait returns the newest frame, not the next one in order.
        time.sleep(0.05)
        g = s.wait_newer(f.seq, timeout=2)
        assert g.seq > f.seq + 5
        assert (g.pixels == g.seq & 0xFF).all()


def test_wait_newer_times_out(helper):
    with ScreenStream(synthetic=(8, 8), fps=1, helper=helper) as s:
        f = s.wait_newer(0, timeout=3)
        t = time.monotonic()
        assert s.wait_newer(f.seq, timeout=0.2) is None
        assert 0.19 <= time.monotonic() - t < 0.5
        assert s.wait_newer(f.seq, timeout=0) is None


def test_zero_copy_frame_goes_stale_when_slot_is_reused(helper):
    with ScreenStream(synthetic=(32, 32), fps=200, slots=3, helper=helper) as s:
        f = s.wait_newer(0, timeout=2, copy=False)
        assert f.intact()
        s.wait_newer(f.seq + 3, timeout=2)
        assert not f.intact()


def test_frame_metadata_and_timestamps(helper):
    with ScreenStream(synthetic=(16, 16), fps=100, helper=helper) as s:
        f = s.wait_newer(0, timeout=2)
        assert f.capture_ns <= f.publish_ns <= f.read_ns
        assert f.region == (0.0, 0.0, 16.0, 16.0)


def test_helper_keeps_writing_while_nobody_reads(helper):
    # Each frame queues an 8-byte wake-up on a pipe nobody drains; once the pipe is full
    # the helper must drop wake-ups instead of blocking.
    with ScreenStream(synthetic=(8, 8), fps=1000, helper=helper) as s:
        s.wait_newer(0, timeout=2)
        time.sleep(3.0)
        a = s.latest_seq
        time.sleep(0.5)
        b = s.latest_seq
        assert a > 2000 and b - a > 300
        assert s.wait_newer(b, timeout=1).seq > b


def test_helper_exits_when_parent_side_goes_away(helper):
    s = ScreenStream(synthetic=(8, 8), fps=60, helper=helper).start()
    proc = s._proc
    proc.stdin.close()  # what the OS does when the Python process dies
    assert proc.wait(timeout=2) == 0
    s.close()


def test_helper_death_is_reported(helper):
    s = ScreenStream(synthetic=(8, 8), fps=60, helper=helper).start()
    try:
        f = s.wait_newer(0, timeout=2)
        s._proc.terminate()
        with pytest.raises(ScreenCaptureError):
            for _ in range(100):
                s.wait_newer(f.seq + 10**9, timeout=0.05)
    finally:
        s.close()


def test_bad_arguments_raise(helper):
    with pytest.raises(ScreenCaptureError):
        ScreenStream(synthetic=(8, 8), fps=0, helper=helper).start()
