import numpy as np
import pytest

from openskydive.streams import ChangeGate, detect_change


def frame(h=120, w=160, value=30):
    f = np.full((h, w, 4), value, np.uint8)
    f[..., 3] = 255
    return f


def test_identical_frames_unchanged():
    a = frame()
    c = detect_change(a, a.copy())
    assert not c.changed and c.bbox is None


def test_bbox_of_a_changed_block():
    a, b = frame(), frame()
    b[10:20, 30:45, 2] = 200
    c = detect_change(a, b)
    assert c.changed and c.bbox == (30, 10, 45, 20)


def test_single_pixel_at_corner():
    a, b = frame(), frame()
    b[-1, -1, 0] ^= 1
    assert detect_change(a, b).bbox == (159, 119, 160, 120)


def test_threshold_ignores_small_noise_and_keeps_real_change():
    a, b = frame(), frame()
    b[:, :, :3] += np.random.default_rng(0).integers(0, 4, size=(120, 160, 3), dtype=np.uint8)
    b[50:60, 70:80, 1] = 250
    assert detect_change(a, b, threshold=0).bbox == (0, 0, 160, 120)
    assert detect_change(a, b, threshold=8).bbox == (70, 50, 80, 60)
    c = a.copy()
    c[..., :3] += 3
    assert not detect_change(a, c, threshold=8).changed


def test_step_subsamples_and_widens_box_to_cells():
    a, b = frame(), frame()
    b[16:18, 32:34, 0] = 0
    assert detect_change(a, b, step=8).bbox == (32, 16, 40, 24)
    c = frame()
    c[17, 33, 0] = 0  # off the sampling grid: missed by design
    assert not detect_change(a, c, step=8).changed


def test_shape_change_reports_full_frame():
    assert detect_change(frame(), frame(h=60)).bbox == (0, 0, 160, 60)


def test_gate_remembers_previous_frame():
    g = ChangeGate()
    a = frame()
    assert g.update(a).bbox == (0, 0, 160, 120)  # first frame: everything is new
    assert not g.update(a.copy()).changed
    b = a.copy()
    b[0, 0, 0] = 99
    assert g.update(b).bbox == (0, 0, 1, 1)
    assert not g.update(b.copy()).changed


@pytest.mark.parametrize("step", [1, 2, 4])
def test_matches_brute_force(step):
    rng = np.random.default_rng(step)
    for _ in range(20):
        a = rng.integers(0, 256, size=(64, 80, 4), dtype=np.uint8)
        b = a.copy()
        y0, x0 = rng.integers(0, 60), rng.integers(0, 76)
        b[y0:y0 + 3, x0:x0 + 3] ^= 0x80
        diff = (np.abs(a[::step, ::step].astype(int) - b[::step, ::step]).max(axis=2) > 0)
        ys, xs = np.nonzero(diff)
        got = detect_change(a, b, step=step)
        if ys.size == 0:
            assert not got.changed
        else:
            assert got.bbox == (xs.min() * step, ys.min() * step,
                                min((xs.max() + 1) * step, 80), min((ys.max() + 1) * step, 64))
