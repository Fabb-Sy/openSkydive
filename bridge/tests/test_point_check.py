"""locate's check of a candidate point: the text under it, from the driver's text recognition.

The driver code is run here against stand-ins shaped as the driver's objects (8f79c0b):
``Observation.screenshot`` is the source capture (on Retina larger than the delivered picture),
``Observation.visual.elements`` are ``VisualElement``s with ``rect`` = (x, y, width, height) in
that capture's pixels, and ``visual`` is None where no text was recognised.
"""

import contextlib
import io
import struct
from types import SimpleNamespace

from openskydive_bridge.point_check import MARK, check_code, parse, text_at, text_checker
from openskydive_bridge.window_frames import Frame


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


# A 1440x900 pt window on Retina: captured at 2880x1800, delivered at 1944x1215.
FRAME = Frame(b"", 1944, 1215, 0.0, on_screen=True)
CAPTURE = SimpleNamespace(screenshot=bytearray(png_header(2880, 1800)), visual=SimpleNamespace(
    elements=(element("Cancel", 1400, 1000, 160, 50), element("Save changes", 1600, 1000, 240, 50)), detail=""))


def reply(printed: str):
    return SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text="Image 2.1\n" + printed)])


def test_the_driver_code_reads_once_with_text_recognition_and_prints_the_lines():
    printed = run_driver_code(check_code("Settings"), CAPTURE)
    found = parse(reply(printed))
    assert found["source"] == [2880, 1800]
    assert found["elements"] == [["Cancel", 1400, 1000, 160, 50], ["Save changes", 1600, 1000, 240, 50]]


def test_the_text_under_the_point_is_given_in_the_delivered_pictures_pixels():
    found = parse(reply(run_driver_code(check_code("Settings"), CAPTURE)))
    # Cancel's middle, (1480, 1025) in the capture, is (999, 692) in the delivered picture.
    checked = text_at(found, FRAME, 999, 692)
    assert checked.result == "text" and checked.text == "Cancel"
    assert 'the text "Cancel"' in checked.note and "Judge from it" in checked.note
    assert text_at(found, FRAME, 1215, 692).text == "Save changes"


def test_no_text_under_the_point_is_said_and_not_taken_as_a_match():
    found = parse(reply(run_driver_code(check_code("Settings"), CAPTURE)))
    checked = text_at(found, FRAME, 200, 200)
    assert checked.result == "no_text" and checked.text is None and "Not checked against a name" in checked.note


def test_without_text_recognition_or_a_known_capture_it_is_not_checked():
    nothing = SimpleNamespace(screenshot=bytearray(png_header(2880, 1800)), visual=None)
    found = parse(reply(run_driver_code(check_code("A"), nothing)))
    assert text_at(found, FRAME, 999, 692).result == "unchecked"
    unknown = SimpleNamespace(screenshot=None, visual=CAPTURE.visual)
    assert text_at(parse(reply(run_driver_code(check_code("A"), unknown))), FRAME, 999, 692).result == "unchecked"
    resized = SimpleNamespace(screenshot=bytearray(png_header(2880, 2400)), visual=CAPTURE.visual)
    checked = text_at(parse(reply(run_driver_code(check_code("A"), resized))), FRAME, 999, 692)
    assert checked.result == "unchecked" and "changed size" in checked.note


def test_a_reply_without_the_line_or_with_bad_json_is_nothing():
    assert parse(reply("no line here")) is None
    assert parse(reply(MARK + "{not json")) is None


async def test_the_check_is_asked_about_and_any_failure_leaves_it_unchecked():
    asked, calls = [], []

    async def allow(title, code):
        asked.append(title)

    async def call(name, arguments):
        calls.append(arguments["title"])
        return reply(run_driver_code(arguments["code"], CAPTURE))

    checked = await text_checker(call, allow)("Settings", FRAME, 999, 692)
    assert checked.text == "Cancel" and asked == calls == ["Check the point"]

    async def refuse(title, code):
        return "Not run: paused"

    async def broken(name, arguments):
        raise ConnectionError("gone")

    async def failed(name, arguments):
        return SimpleNamespace(isError=True, content=[])

    for checker in (text_checker(call, refuse), text_checker(broken, allow), text_checker(failed, allow)):
        assert (await checker("Settings", FRAME, 999, 692)).result == "unchecked"


def test_linux_without_text_recognition_is_not_checked_and_says_why():
    """Driver 8f79c0b on Linux: visual is an index with no elements and a detail, not None."""
    detail = "Visual references require a driver that supplies OCR capture metadata (currently Windows)."
    linux = SimpleNamespace(screenshot=bytearray(png_header(1344, 838)),
                            visual=SimpleNamespace(elements=(), detail=detail))
    checked = text_at(parse(reply(run_driver_code(check_code("A"), linux))), Frame(b"", 1344, 838, 0.0), 300, 200)
    assert checked.result == "unchecked" and "no text under the point" not in checked.note
    assert detail in checked.note
