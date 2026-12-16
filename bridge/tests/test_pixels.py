from io import BytesIO

import pytest
from PIL import Image

from openskydive_bridge.pixels import RADIUS, Unreadable, box_around, compare, decode


def png(image: Image.Image) -> bytes:
    out = BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def window(width=200, height=100, colour=(240, 240, 240)) -> Image.Image:
    return Image.new("RGB", (width, height), colour)


def test_a_picture_decodes_to_rgb():
    image = decode(png(Image.new("RGBA", (4, 3), (1, 2, 3, 255))))
    assert image.mode == "RGB" and image.size == (4, 3)


def test_bytes_that_are_not_a_picture_are_unreadable():
    with pytest.raises(Unreadable):
        decode(b"not a picture")


def test_identical_pictures_did_not_change():
    change = compare(window(), window())
    assert not change.changed and change.share == 0 and change.bbox is None


def test_a_change_inside_the_box_is_found_with_where():
    after = window()
    after.paste((0, 0, 0), (50, 40, 60, 50))
    change = compare(window(), after, (40, 30, 70, 60))
    assert change.changed
    assert change.bbox == (50, 40, 60, 50)
    assert change.share == pytest.approx(100 / 900) and change.pixels == 100


def test_a_change_outside_the_box_does_not_count():
    after = window()
    after.paste((0, 0, 0), (150, 10, 190, 90))
    assert not compare(window(), after, (10, 10, 40, 40)).changed


def test_a_blinking_caret_is_not_a_change_however_many_pixels_it_has():
    """B4: a caret is one or two pixels wide; what changed must spread at least MIN_SIDE each way."""
    after = window(800, 600)
    after.paste((0, 0, 0), (100, 100, 102, 140))  # 80 pixels, 2 px wide
    change = compare(window(800, 600), after)
    assert not change.changed and change.pixels == 80


def test_a_few_scattered_pixels_are_not_enough():
    after = window(800, 600)
    for x in range(0, 40, 4):
        after.putpixel((100 + x, 100 + x // 4), (0, 0, 0))  # 10 pixels over a 37x10 box
    assert not compare(window(800, 600), after).changed


def test_small_shifts_in_colour_are_not_a_change_but_a_light_selection_colour_is():
    assert not compare(window(), window(colour=(250, 250, 250))).changed
    white = window(colour=(255, 255, 255))
    assert compare(white, window(colour=(0xE8, 0xF0, 0xFE))).changed  # macOS-like light selection


def test_pictures_of_different_sizes_cannot_be_compared():
    change = compare(window(200, 100), window(210, 100))
    assert not change.changed and not change.comparable and "differ in size" in change.describe()


def test_the_box_is_the_same_size_in_any_window_and_stays_inside_the_picture():
    assert box_around(2, 3, 100, 80) == (0, 0, 2 + RADIUS + 1, 3 + RADIUS + 1)
    for width, height in ((1000, 800), (1944, 1215)):
        x0, y0, x1, y1 = box_around(500, 400, width, height)
        assert (x1 - x0) == (y1 - y0) == 2 * RADIUS + 1
    assert box_around(995, 795, 1000, 800)[2:] == (1000, 800)
