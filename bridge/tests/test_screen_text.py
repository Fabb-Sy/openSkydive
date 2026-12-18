"""screen_text: the Linux text recognition, in the driver's visualText shape, and where its lines go."""

import asyncio
import base64
import importlib.util
import time
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from openskydive_bridge import screen_text
from openskydive_bridge.point_check import text_checker, text_at
from openskydive_bridge.window_frames import RULERS, Frame


def _box(x, y, w, h):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


class Engine:
    """RapidOCR's answer shape: ([[box, text, score], ...], timings), or (None, timings) for no text."""

    made = 0

    def __init__(self, lines=None):
        Engine.made += 1
        self.lines = lines
        self.seen = []

    def __call__(self, image):
        self.seen.append(image.size)
        return (self.lines, [0.01, 0.01, 0.01])


def _picture(width=300, height=200, rulers=True):
    image = Image.new("RGB", (width + (RULERS[0] if rulers else 0), height + (RULERS[1] if rulers else 0)), "white")
    ImageDraw.Draw(image).rectangle((0, 0, 9, 9), fill="black")
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue(), image.size


def _result(png, size, mark_line=""):
    caption = f"Image: window {size[0]}x{size[1]} px\nWindow 0: \"Board\", App: Board\n{mark_line}"
    return SimpleNamespace(isError=False, content=[
        {"type": "text", "text": caption},
        {"type": "image", "data": base64.b64encode(png).decode(), "mimeType": "image/png"},
    ])


def test_its_lines_are_the_drivers_visual_text_shape_top_to_bottom_without_noise():
    engine = Engine([[_box(10, 50, 80, 12), "Second  line", 0.9], [_box(10, 10, 60, 12), "First", 0.95],
                     [_box(5, 5, 3, 3), "~", 0.2], [_box(0, 0, 0, 10), "flat", 0.99], [None, "bad", 0.9]])
    visual = screen_text.visual_text(Image.new("RGB", (100, 100)), engine)
    assert visual == {"source": "linuxRapidOCR", "status": "complete", "language": None, "truncated": False,
                      "lines": [{"text": "First", "rect": {"x": 10.0, "y": 10.0, "width": 60.0, "height": 12.0}},
                                {"text": "Second line", "rect": {"x": 10.0, "y": 50.0, "width": 80.0, "height": 12.0}}]}
    assert screen_text.visual_text(Image.new("RGB", (10, 10)), Engine(None))["lines"] == []


def test_more_than_the_contract_holds_is_cut_and_said_so():
    engine = Engine([[_box(0, i * 2, 10, 1), f"line {i}", 0.9] for i in range(screen_text.MAX_LINES + 5)])
    visual = screen_text.visual_text(Image.new("RGB", (10, 10)), engine)
    assert len(visual["lines"]) == screen_text.MAX_LINES and visual["truncated"] and visual["status"] == "partial"


def test_it_is_offered_on_linux_only_and_only_with_rapidocr():
    assert screen_text.unavailable("darwin") and screen_text.recognizer("darwin") is None
    assert screen_text.recognizer("win32") is None
    assert screen_text.unavailable("linux", engine_class=Engine) is None
    if importlib.util.find_spec("rapidocr_onnxruntime") is None:
        why = screen_text.unavailable("linux")
        assert "RapidOCR is not installed" in why and "local-ocr" in why
        assert screen_text.recognizer("linux") is None


def test_the_engine_loads_once_on_first_use():
    Engine.made = 0
    recognize = screen_text.recognizer("linux", engine_class=Engine)
    assert Engine.made == 0
    recognize(Image.new("RGB", (5, 5)))
    recognize(Image.new("RGB", (5, 5)))
    assert Engine.made == 1


def test_lines_go_into_the_capture_pixels_from_the_window_part_of_the_picture():
    png, size = _picture(300, 200)
    seen = []

    def recognize(image):
        seen.append(image.size)
        return {"source": "linuxRapidOCR", "status": "complete", "language": None, "truncated": False,
                "lines": [{"text": "OK", "rect": {"x": 100, "y": 50, "width": 20, "height": 10}}]}

    found = {"source": [600, 400], "elements": [], "detail": "Visual text is unavailable on Linux."}
    filled = screen_text.fill(found, _result(png, size), recognize)
    assert seen == [(300, 200)]  # the rulers are not read
    assert filled["elements"] == [["OK", 200.0, 100.0, 40.0, 20.0]] and filled["detail"] == ""
    assert filled["provider"] == "linuxRapidOCR"
    frame = Frame(png, size[0], size[1], 0.0, margins=RULERS)
    assert text_at(filled, frame, 110, 55).text == "OK"


def test_the_drivers_own_lines_are_kept():
    found = {"source": [10, 10], "elements": [["A", 0, 0, 1, 1]], "detail": ""}
    assert screen_text.fill(found, None, lambda image: pytest.fail("not read")) is found


def test_a_recognition_that_fails_or_takes_too_long_is_an_answer_of_why_never_no_lines():
    png, size = _picture()

    def broken(image):
        raise RuntimeError("onnx")

    found = {"source": None, "elements": None, "detail": ""}
    assert screen_text.fill(found, _result(png, size), broken) == "text recognition failed (RuntimeError)"
    assert screen_text.fill(found, SimpleNamespace(isError=False, content=[]), broken).startswith("no picture")

    def slow(image):
        time.sleep(0.3)
        return {"lines": [], "source": "linuxRapidOCR"}

    answer = asyncio.run(screen_text.filled(found, _result(png, size), slow, timeout=0.05))
    assert answer == "text recognition took longer than 0.05 s"
    assert asyncio.run(screen_text.filled(found, _result(png, size), None)) is found


def test_locates_check_reads_the_text_with_it_and_says_when_it_could_not():
    png, size = _picture(300, 200)
    mark_holder = {}

    async def call(name, arguments):
        import re

        mark = re.search(r"'(OSD_POINT_CHECK_[0-9a-f]+)'", arguments["code"]).group(1)
        mark_holder["mark"] = mark
        header = list(bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"\0\0\0\rIHDR" + (300).to_bytes(4, "big")
                      + (200).to_bytes(4, "big"))
        return _result(png, size, f"{mark} {[header, [], 'unavailable']!r}")

    async def allow(title, code):
        return None

    def recognize(image):
        return {"source": "linuxRapidOCR", "lines": [{"text": "Save", "rect": {"x": 40, "y": 40, "width": 30,
                                                                                 "height": 12}}]}

    frame = Frame(png, size[0], size[1], 0.0, margins=RULERS)
    checked = asyncio.run(text_checker(call, allow, recognize=recognize)("A", frame, 50, 45))
    assert checked.result == "text" and checked.text == "Save"
    unchecked = asyncio.run(text_checker(call, allow)("A", frame, 50, 45))
    assert unchecked.result == "unchecked"

    def broken(image):
        raise OSError("gone")

    failed = asyncio.run(text_checker(call, allow, recognize=broken)("A", frame, 50, 45))
    assert failed.result == "unchecked" and "text recognition failed" in failed.note


@pytest.mark.skipif(importlib.util.find_spec("rapidocr_onnxruntime") is None, reason="needs the local-ocr extra")
def test_rapidocr_reads_a_drawn_word():
    from PIL import ImageFont

    image = Image.new("RGB", (400, 120), "white")
    try:
        font = ImageFont.load_default(size=40)
    except TypeError:  # Pillow without sized default fonts
        font = ImageFont.load_default()
    ImageDraw.Draw(image).text((20, 30), "Game over", fill="black", font=font)
    visual = screen_text.recognizer("linux")(image)
    assert any("game" in line["text"].lower() for line in visual["lines"]), visual
