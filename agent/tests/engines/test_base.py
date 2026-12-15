import numpy as np
import pytest

from openskydive.engines import ClickEngine, Point, bgra_to_rgb, fit_size, unit_to_frame


def test_bgra_to_rgb_swaps_channels_and_drops_alpha():
    px = np.zeros((2, 3, 4), np.uint8)
    px[..., 0], px[..., 1], px[..., 2], px[..., 3] = 10, 20, 30, 255
    rgb = bgra_to_rgb(px)
    assert rgb.shape == (2, 3, 3) and rgb.flags["C_CONTIGUOUS"]
    assert rgb[0, 0].tolist() == [30, 20, 10]


def test_bgra_to_rgb_rejects_other_layouts():
    with pytest.raises(ValueError):
        bgra_to_rgb(np.zeros((4, 4), np.uint8))
    with pytest.raises(ValueError):
        bgra_to_rgb(np.zeros((4, 4, 4), np.float32))


@pytest.mark.parametrize("w,h,side,mult,expect", [
    (1280, 1280, 448, 32, (448, 448)),
    (1280, 1280, 2000, 32, (1280, 1280)),
    (1280, 720, 640, 28, (644, 364)),
    (10, 10, 448, 32, (32, 32)),
])
def test_fit_size(w, h, side, mult, expect):
    got = fit_size(w, h, side, mult)
    assert got == expect and got[0] % mult == 0 and got[1] % mult == 0


def test_unit_to_frame_scales_and_clamps():
    assert unit_to_frame(0.5, 0.25, 1280, 640) == (640.0, 160.0)
    assert unit_to_frame(-0.1, 1.3, 100, 100) == (0.0, 100.0)


def test_protocol_is_structural():
    class Fake:
        name = "fake"

        def locate(self, pixels, instruction):
            return Point(1.0, 2.0, 0.5)

    assert isinstance(Fake(), ClickEngine)
