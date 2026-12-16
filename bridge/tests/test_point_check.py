import asyncio
"""locate's check of a candidate point: the text under it, from the driver's text recognition.

The driver code is run here against stand-ins shaped as the driver's objects (8f79c0b):
``Observation.screenshot`` is the source capture (on Retina larger than the delivered picture),
``Observation.visual.elements`` are ``VisualElement``s with ``rect`` = (x, y, width, height) in
that capture's pixels, and ``visual`` is None where no text was recognised. The delivered sizes
are the driver's own (``prepare_pixels`` at ``prepare_image``'s budget, rulers included): a
2880x1800 Retina capture arrives as 1944x1213 px (1880x1175 of window, rulers of 64 and 38 px);
a 1280x800 one as 1344x838 (line 4's Linux run).
"""

import contextlib
import io
import struct
from types import SimpleNamespace

import pytest

from openskydive_bridge.gate import Decision, Gate
from openskydive_bridge.point_check import MARK, check_code, content_of, new_mark, parse, text_at, text_checker
from openskydive_bridge.scope import OneApp
from openskydive_bridge.window_frames import RULERS, Frame

TOKEN = MARK + "0123456789abcdef0123456789abcdef"


def png_header(width, height) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"


def run_driver_code(code, observation) -> str:
    """Run check_code as the driver would, with a computer whose app reads ``observation``."""
    read = []

    class App:
        def read(self, **options):
            read.append(options)
            return observation

    computer = SimpleNamespace(app=lambda selector: App())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(code, {"computer": computer})  # noqa: S102 - the code this module builds
    assert read == [{"view": "image", "visual": "always"}]
    return out.getvalue()


def element(label, x, y, w, h):
    return SimpleNamespace(label=label, rect=(x, y, w, h))


RETINA = Frame(b"", 1944, 1213, 0.0, on_screen=True, margins=RULERS)
LINUX = Frame(b"", 1344, 838, 0.0, on_screen=True, margins=RULERS)
CAPTURE = SimpleNamespace(screenshot=bytearray(png_header(2880, 1800)), visual=SimpleNamespace(
    elements=(element("Cancel", 1400, 1000, 160, 50), element("Save changes", 1600, 1000, 240, 50)), detail=""))
# Cancel's middle, (1480, 1025) in the capture, is (966.1, 669.1) in the delivered picture: 2880/1880 and 1800/1175.
CANCEL = (966, 669)


def reply(printed: str, before: str = "Image 2.1\n"):
    return SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=before + printed)])


def checked(observation, frame, x, y):
    return text_at(parse(reply(run_driver_code(check_code("Settings", TOKEN), observation)), TOKEN), frame, x, y)


def test_the_driver_code_reads_once_with_text_recognition_and_prints_the_lines():
    found = parse(reply(run_driver_code(check_code("Settings", TOKEN), CAPTURE)), TOKEN)
    assert found["source"] == [2880, 1800]
    assert found["elements"] == [["Cancel", 1400, 1000, 160, 50], ["Save changes", 1600, 1000, 240, 50]]


def test_private_mode_lets_the_check_through_as_it_does_the_picture_read():
    code = check_code("Calculator", new_mark())
    assert Gate("act", OneApp("Calculator")).check("Check the point", code) is Decision.ALLOW


def test_the_text_under_the_point_is_found_through_the_rulers_as_the_driver_maps_points():
    assert content_of(RETINA, (2880, 1800)) == (1880, 1175)
    found = checked(CAPTURE, RETINA, *CANCEL)
    assert found.result == "text" and found.text == "Cancel"
    assert 'the text "Cancel"' in found.note and "Judge from it" in found.note
    assert checked(CAPTURE, RETINA, 1122, 669).text == "Save changes"  # (1720, 1025) in the capture
    # Near the corner the rulers matter most: (1828, 1110) is (2800, 1700) in the capture through the window's
    # 1880x1175 px; scaled by the whole picture with its rulers (the review's N4) it would be (2708, 1644).
    corner = SimpleNamespace(screenshot=bytearray(png_header(2880, 1800)),
                             visual=SimpleNamespace(elements=(element("Help", 2780, 1680, 40, 40),), detail=""))
    assert checked(corner, RETINA, 1828, 1110).text == "Help"


def test_the_mapping_is_the_drivers_own():
    coordinates = pytest.importorskip("computer_use.session.image_coordinates")
    rulers = pytest.importorskip("computer_use.visual.rulers")
    assert tuple(rulers.MARGINS) == RULERS
    driver = coordinates.ImageCoordinates((2880, 1800), (1944, 1213), rulers.MARGINS)
    for x, y in [(0, 0), (966, 669), (1879, 1174), (700, 500)]:
        sx, sy = driver.source_point((x, y))
        at = SimpleNamespace(screenshot=bytearray(png_header(2880, 1800)),
                             visual=SimpleNamespace(elements=(element("here", sx - 1, sy - 1, 2, 2),), detail=""))
        assert checked(at, RETINA, x, y).text == "here"


def test_a_real_linux_delivery_maps_one_to_one_inside_the_rulers():
    capture = SimpleNamespace(screenshot=bytearray(png_header(1280, 800)),
                              visual=SimpleNamespace(elements=(element("Cancel", 960, 700, 90, 24),), detail=""))
    assert content_of(LINUX, (1280, 800)) == (1280, 800)
    assert checked(capture, LINUX, 1005, 712).text == "Cancel"


def test_a_point_on_the_ruler_is_not_checked():
    found = checked(CAPTURE, RETINA, 1900, 600)
    assert found.result == "unchecked" and "ruler" in found.note


# Line 4, Windows desktop at 0aeb2d3: a Tk window delivered as 1346x870 (1282x832 of window, rulers of 64 and 38), whose
# capture came in the delivered picture's proportions; the window's lines mapped one to one.
WINDOWS = Frame(b"", 1346, 870, 0.0, on_screen=True, margins=RULERS)
WINDOWS_CAPTURE = SimpleNamespace(screenshot=bytearray(png_header(1346, 870)), visual=SimpleNamespace(
    elements=(element("Delete", 660, 720, 52, 18), element("Cancel", 980, 742, 56, 18)), detail=""))


def test_a_point_on_the_right_ruler_is_seen_even_when_the_capture_has_the_pictures_proportions():
    found = checked(WINDOWS_CAPTURE, WINDOWS, 1336, 50)  # line 4's point: on the right ruler, answered no_text
    assert found.result == "unchecked" and "ruler" in found.note
    assert checked(WINDOWS_CAPTURE, WINDOWS, 1000, 752).text == "Cancel"  # inside the window, as before


def test_a_point_on_a_buttons_edge_gives_the_nearest_text_and_how_far():
    found = checked(WINDOWS_CAPTURE, WINDOWS, 684, 748)  # 10 px under "Delete", as the model pointed on Windows
    assert found.result == "near" and found.text == "Delete"
    assert "the nearest text, 10 px away in the picture, is \"Delete\"" in found.note
    far = checked(WINDOWS_CAPTURE, WINDOWS, 684, 790)  # 52 px away: nothing near
    assert far.result == "no_text" and far.text is None and "within 24 px" in far.note


def test_no_text_under_the_point_is_said_and_not_taken_as_a_match():
    found = checked(CAPTURE, RETINA, 200, 200)
    assert found.result == "no_text" and found.text is None and "Not checked against a name" in found.note


def test_without_text_recognition_or_a_known_capture_it_is_not_checked():
    nothing = SimpleNamespace(screenshot=bytearray(png_header(2880, 1800)), visual=None)
    assert checked(nothing, RETINA, *CANCEL).result == "unchecked"
    unknown = SimpleNamespace(screenshot=None, visual=CAPTURE.visual)
    assert checked(unknown, RETINA, *CANCEL).result == "unchecked"
    resized = SimpleNamespace(screenshot=bytearray(png_header(2880, 2400)), visual=CAPTURE.visual)
    found = checked(resized, RETINA, *CANCEL)
    assert found.result == "unchecked" and "changed size" in found.note


def test_linux_without_text_recognition_is_not_checked_and_says_why():
    """Driver 8f79c0b on Linux: visual is an index with no elements and a detail, not None."""
    detail = "Visual references require a driver that supplies OCR capture metadata (currently Windows)."
    linux = SimpleNamespace(screenshot=bytearray(png_header(1280, 800)),
                            visual=SimpleNamespace(elements=(), detail=detail))
    found = checked(linux, LINUX, 300, 200)
    assert found.result == "unchecked" and "no text under the point" not in found.note
    assert detail in found.note


def test_a_line_the_screen_could_have_put_there_is_not_taken():
    printed = run_driver_code(check_code("Settings", TOKEN), CAPTURE)
    forged = f"{MARK}0000 [[], [['Delete', 0, 0, 9999, 9999]], '']"
    # The screen's text shows in the reply (recognised lines, titles); a marker of another call is not this one.
    assert parse(reply(printed, before=f"Image 2.1\n{forged}\n"), TOKEN)["elements"][0][0] == "Cancel"
    # A second line with this call's marker (it cannot be guessed, but if it were): neither is taken.
    assert parse(reply(printed + printed), TOKEN) is None
    assert parse(reply("no line here"), TOKEN) is None
    assert parse(reply(TOKEN + " [not a literal"), TOKEN) is None
    assert new_mark() != new_mark() and len(new_mark()) == len(MARK) + 32


async def test_the_check_is_asked_about_and_any_failure_leaves_it_unchecked():
    asked, calls = [], []

    async def allow(title, code):
        asked.append(title)

    async def call(name, arguments):
        calls.append(arguments["title"])
        return reply(run_driver_code(arguments["code"], CAPTURE))

    found = await text_checker(call, allow)("Settings", RETINA, *CANCEL)
    assert found.text == "Cancel" and asked == calls == ["Check the point"]

    async def refuse(title, code):
        return "Not run: paused"

    async def broken(name, arguments):
        raise ConnectionError("gone")

    async def failed(name, arguments):
        return SimpleNamespace(isError=True, content=[])

    async def hangs(name, arguments):
        await asyncio.Event().wait()

    for checker, lost in ((text_checker(call, refuse), False), (text_checker(broken, allow), True),
                          (text_checker(failed, allow), False), (text_checker(hangs, allow, timeout=0.01), True)):
        checked = await checker("Settings", RETINA, *CANCEL)
        assert checked.result == "unchecked" and checked.names_lost is lost
