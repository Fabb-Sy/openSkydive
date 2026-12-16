"""region_change on pictures of real sizes: a 1440x900 pt window on a Retina display, delivered at 1944x1215 px.

The driver delivers at most 2048 px on the longer side, so 1 pt is about 1.35 px here: a 22 pt
checkbox is about 30 px a side, a 16 pt icon about 22 px.
"""

from io import BytesIO

from PIL import Image, ImageDraw

from openskydive_bridge.pixel_check import CHANGED, UNCHANGED, UNKNOWN, region_verdict
from openskydive_bridge.pixels import decode
from openskydive_bridge.window_frames import Frame

SIZE = (1944, 1215)


def page():
    image = Image.new("RGB", SIZE, (246, 246, 246))
    draw = ImageDraw.Draw(image)
    for row in range(0, SIZE[1], 60):  # rows of text-like marks, as a settings window has
        draw.rectangle((120, row + 20, 700, row + 32), fill=(60, 60, 60))
    return image


def checkbox(image, ticked, at=(900, 400), side=30):
    draw = ImageDraw.Draw(image)
    x, y = at
    draw.rectangle((x - side // 2, y - side // 2, x + side // 2, y + side // 2), fill=(255, 255, 255),
                   outline=(150, 150, 150))
    if ticked:
        draw.rectangle((x - side // 2, y - side // 2, x + side // 2, y + side // 2), fill=(10, 100, 230))
        draw.line((x - 8, y, x - 2, y + 7, x + 9, y - 8), fill=(255, 255, 255), width=3)
    return image


def frame_of(image, **facts):
    out = BytesIO()
    image.save(out, "PNG")
    return Frame(out.getvalue(), image.width, image.height, 0.0, **facts)


class After:
    """The pictures after the step, in turn (the last one repeats)."""

    def __init__(self, *frames):
        self.frames = list(frames)

    async def latest(self, app):
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]


async def nap(seconds):
    return


def check(before_image, *after, at=(900, 400)):
    before = frame_of(before_image, on_screen=True)
    return region_verdict(After(*after), "Settings", (before, decode(before.data)), at, timeout=0, sleep=nap)


async def test_a_ticked_22pt_checkbox_in_a_large_window_is_a_change():
    before = checkbox(page(), ticked=False)
    after = frame_of(checkbox(page(), ticked=True), on_screen=True)
    verdict = await check(before, after)
    assert verdict.state == CHANGED


async def test_a_small_icon_that_turns_colour_is_a_change():
    before = page()
    after = page()
    ImageDraw.Draw(before).ellipse((1490, 589, 1511, 610), fill=(140, 140, 140))  # a 16 pt icon
    ImageDraw.Draw(after).ellipse((1490, 589, 1511, 610), fill=(10, 100, 230))
    assert (await check(before, frame_of(after, on_screen=True), at=(1500, 600))).state == CHANGED


async def test_a_light_selection_colour_behind_a_row_is_a_change():
    before = page()
    after = page()
    ImageDraw.Draw(before).rectangle((100, 230, 1844, 270), fill=(255, 255, 255))
    ImageDraw.Draw(after).rectangle((100, 230, 1844, 270), fill=(0xE8, 0xF0, 0xFE))
    assert (await check(before, frame_of(after, on_screen=True), at=(900, 250))).state == CHANGED


async def test_nothing_changed_is_unchanged():
    image = checkbox(page(), ticked=False)
    assert (await check(image, frame_of(image, on_screen=True))).state == UNCHANGED


async def test_a_change_elsewhere_in_the_window_does_not_count():
    before = checkbox(page(), ticked=False)
    after = checkbox(checkbox(page(), ticked=False), ticked=True, at=(1600, 1000))
    assert (await check(before, frame_of(after, on_screen=True))).state == UNCHANGED


async def test_a_picture_of_another_size_cannot_tell_and_is_not_held():
    before = page()
    bigger = Image.new("RGB", (1944, 1300), (246, 246, 246))
    verdict = await check(before, frame_of(bigger, on_screen=True))
    assert verdict.state == UNKNOWN and "changed size" in verdict.detail


async def test_a_window_gone_from_the_screen_after_the_step_cannot_tell():
    before = page()
    verdict = await check(before, frame_of(page(), on_screen=False))
    assert verdict.state == UNKNOWN and "not on screen" in verdict.detail
    assert (await check(before, "the read was refused")).state == UNKNOWN


async def test_a_checkbox_that_only_gains_a_tick_is_a_change():
    before = checkbox(page(), ticked=False)
    after = checkbox(page(), ticked=False)
    ImageDraw.Draw(after).line((892, 400, 898, 407, 909, 392), fill=(40, 40, 40), width=2)  # about 50 px
    assert (await check(before, frame_of(after, on_screen=True))).state == CHANGED


async def test_a_thin_focus_ring_around_the_control_is_not_a_change():
    """A 1 px ring around a 120x40 px button, and a 2 px ring around a 22 pt checkbox: the control
    only gained focus, which is no evidence that the click did what it was for."""
    before = page()
    after = page()
    ImageDraw.Draw(after).rectangle((840, 380, 960, 420), outline=(10, 100, 230), width=1)
    assert (await check(before, frame_of(after, on_screen=True))).state == UNCHANGED
    before = checkbox(page(), ticked=False)
    after = checkbox(page(), ticked=False)
    ImageDraw.Draw(after).rectangle((882, 382, 918, 418), outline=(10, 100, 230), width=2)
    assert (await check(before, frame_of(after, on_screen=True))).state == UNCHANGED


async def test_a_spinner_beside_the_point_is_not_a_change():
    before = page()
    after = page()
    ImageDraw.Draw(after).rectangle((938, 398, 943, 403), fill=(80, 80, 80))  # 5x5 px, 40 px to the right
    assert (await check(before, frame_of(after, on_screen=True))).state == UNCHANGED


async def test_a_caret_at_the_point_is_not_a_change():
    before = page()
    after = page()
    ImageDraw.Draw(after).rectangle((900, 385, 901, 415), fill=(0, 0, 0))  # 2 px wide
    assert (await check(before, frame_of(after, on_screen=True))).state == UNCHANGED


async def test_a_tick_still_counts_when_the_point_is_off_the_boxs_centre():
    before = checkbox(page(), ticked=False)
    after = checkbox(page(), ticked=False)
    ImageDraw.Draw(after).line((892, 400, 898, 407, 909, 392), fill=(40, 40, 40), width=2)
    for at in ((894, 406), (907, 395)):
        assert (await check(before, frame_of(after, on_screen=True), at=at)).state == CHANGED, at


def test_the_model_is_told_the_three_results_apart_and_never_to_repeat_a_step_that_cannot_be_told():
    from openskydive_bridge.pixel_check import Verdict, logged, told

    changed = told(Verdict(CHANGED, "the pixels around (900, 400) changed (61 pixels changed over 18x16 px)"))
    unchanged = told(Verdict(UNCHANGED, "the pixels around (900, 400) did not change within 1.5 s"))
    unknown = told(Verdict(UNKNOWN, "the window's picture changed size"))
    assert changed.startswith("ran, and the pixels around (900, 400) changed")
    assert unchanged.startswith("ran, but the pixels around (900, 400) did not change") and "Read the app" in unchanged
    assert unknown.startswith("ran; whether it took effect cannot be told: the window's picture changed size")
    assert "Do not repeat this step" in unknown and "read the app once" in unknown
    for text in (changed, unchanged, unknown):
        assert "check failed" not in text
    assert [logged(Verdict(state, "")) for state in (CHANGED, UNCHANGED, UNKNOWN)] == ["ok", "unchanged", "cannot tell"]
