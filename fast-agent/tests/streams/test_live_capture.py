"""Live ScreenCaptureKit capture. Manual: needs Screen Recording for SkydiveCapture.app.

    OPENSKYDIVE_LIVE=1 PYTHONPATH=. python -m pytest tests/streams/test_live_capture.py

Grant once in System Settings > Privacy & Security > Screen & System Audio Recording to
native/dist/SkydiveCapture.app (bundle id dev.openskydive.capture, built by native/build.sh).
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

from openskydive.streams import ScreenStream, list_displays, point_to_pixel

FLIPWIN = Path(__file__).resolve().parents[2] / "native" / ".build" / "release" / "skydive-flipwin"

pytestmark = pytest.mark.skipif(os.environ.get("OPENSKYDIVE_LIVE") != "1",
                                reason="live capture needs Screen Recording; set OPENSKYDIVE_LIVE=1")

RECT = (300.0, 250.0, 120.0, 120.0)  # flip window, on the main display
REGION = (200.0, 150.0, 640.0, 640.0)


@pytest.fixture
def flipwin(helper):
    p = subprocess.Popen([str(FLIPWIN), "--rect", ",".join(map(str, RECT))],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    assert p.stdout.readline().strip() == "ready"
    yield p
    p.stdin.write("q\n")
    p.stdin.flush()
    p.wait(timeout=2)


def _cmd(p, s):
    p.stdin.write(s + "\n")
    p.stdin.flush()


def test_region_capture_sees_colour_flip(helper, flipwin):
    with ScreenStream(region=REGION, helper=helper) as s:
        main = next(d for d in list_displays(helper) if d["main"])
        assert s.region == REGION
        assert s.scale[0] == pytest.approx(main["pixel_width"] / main["width"])
        cx, cy = point_to_pixel(RECT[0] + 60, RECT[1] + 60, s.region, s.scale)
        for colour, channel in [("ff0000", 2), ("0000ff", 0), ("ff0000", 2)]:
            seq = s.latest_seq
            _cmd(flipwin, "c " + colour)
            deadline = time.monotonic() + 2
            while True:
                f = s.wait_newer(seq, timeout=max(0.0, deadline - time.monotonic()))
                assert f is not None, f"colour {colour} never appeared"
                seq = f.seq
                if f.pixels[cy, cx, channel] > 160 and f.pixels[cy, cx, 2 - channel] < 100:
                    break
            assert f.read_ns - f.arrival_ns < 50e6
            # The window's centre pixel maps back to the window's centre in screen points.
            x, y = f.to_point(cx, cy)
            assert abs(x - (RECT[0] + 60)) <= 1 and abs(y - (RECT[1] + 60)) <= 1


def test_full_display_frame_rate(helper, flipwin):
    _cmd(flipwin, "a 2")
    with ScreenStream(display=next(d["id"] for d in list_displays(helper) if d["main"]), helper=helper) as s:
        seq = s.wait_newer(0, timeout=3).seq
        t0, n = time.monotonic(), 0
        while time.monotonic() - t0 < 2:
            f = s.wait_newer(seq, timeout=1, copy=False)
            seq, n = f.seq, n + 1
        assert n / 2 > 40  # ~58 fps measured on a 60 Hz display
