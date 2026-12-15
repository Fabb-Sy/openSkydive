import pytest

from openskydive.streams import pixel_to_point, point_to_pixel


def test_pixel_centre_maps_into_region_at_retina_scale():
    region, scale = (100.0, 200.0, 640.0, 640.0), (2.0, 2.0)
    assert pixel_to_point(0, 0, region, scale) == (100.25, 200.25)
    assert pixel_to_point(1279, 1279, region, scale) == (739.75, 839.75)
    assert pixel_to_point(640, 320, region, scale) == (420.25, 360.25)


def test_second_display_offset_at_scale_one():
    # A display to the right of a 1710-point-wide main display.
    region, scale = (1710.0, 0.0, 1920.0, 1080.0), (1.0, 1.0)
    assert pixel_to_point(0, 0, region, scale) == (1710.5, 0.5)
    assert pixel_to_point(1919, 1079, region, scale) == (3629.5, 1079.5)


def test_non_integer_scale():
    region, scale = (0.0, 0.0, 1710.0, 1107.0), (1.0, 1.0)
    region2, scale2 = (0.0, 0.0, 1710.0, 1107.0), (2880 / 1710, 1864 / 1107)
    assert pixel_to_point(0, 0, region, scale) == (0.5, 0.5)
    x, y = pixel_to_point(2879, 1863, region2, scale2)
    assert x == pytest.approx(1710 - 0.5 * 1710 / 2880)
    assert y == pytest.approx(1107 - 0.5 * 1107 / 1864)


@pytest.mark.parametrize("scale", [(1.0, 1.0), (2.0, 2.0), (2880 / 1710, 1864 / 1107)])
def test_round_trip(scale):
    region = (37.0, 11.0, 640.0, 480.0)
    for px, py in [(0, 0), (5, 7), (100, 300), (int(639 * scale[0]), int(479 * scale[1]))]:
        assert point_to_pixel(*pixel_to_point(px, py, region, scale), region, scale) == (px, py)
