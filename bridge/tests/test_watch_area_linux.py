"""watch_and_click's area mode on Linux: the window's text from screen_text, and every stop still holds.

The Linux driver (computer-use 8f79c0b) gives a window picture with no text lines. Here every look goes through the
bridge's own ``TextFrames`` over a driver that answers as that one does, and the lines come from ``screen_text``
with a recognizer that reads the scene drawn (RapidOCR itself is tested in test_screen_text). The loop is the same
on every system; these hold that nothing in it is lost where the text comes from the bridge instead of the driver.
"""

import base64
import re
from types import SimpleNamespace

from openskydive_bridge.watch_area import MAX_AGE
from openskydive_bridge.watch_click import TextFrames

from .test_watch_area import SIZE, Hands, Stream, StreamDesk, at, board, clicked, go, loop, moving

_PNG = bytes([137, 80, 78, 71, 13, 10, 26, 10])


def _capture_header(width, height):
    """The first 24 bytes of a PNG of width x height: what the check code prints of the driver's capture."""
    return list(_PNG + b"\0\0\0\rIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big"))


class LinuxDesk(StreamDesk):
    """As ``StreamDesk``, with looks through ``TextFrames`` over a driver with no text recognition (Linux)."""

    def __init__(self, scenes, ocr_fails_after=None, **kwargs):
        super().__init__(scenes, **kwargs)
        self.recognised, self.ocr_fails_after = 0, ocr_fails_after
        self.looks = TextFrames(self.call, self.allow, clock=self.clock, recognize=self.recognize)

    async def allow(self, title, code):
        return None

    async def call(self, name, arguments):
        mark = re.search(r"'(OSD_POINT_CHECK_[0-9a-f]+)'", arguments["code"]).group(1)
        self.now += self.read_takes
        scene = self.scenes.pop(0) if len(self.scenes) > 1 else self.scenes[0]
        self.last = self.read_scene = scene  # a stream frame may change ``last`` before the text is read
        frame, _ = board(**scene)
        width, height = scene.get("size", SIZE)
        printed = repr([_capture_header(width * 2, height * 2), [], "Visual text is unavailable on Linux."])
        text = f"Image: window {frame.width}x{frame.height} px\n{frame.caption}\n{mark} {printed}"
        return SimpleNamespace(isError=False, content=[
            {"type": "text", "text": text},
            {"type": "image", "data": base64.b64encode(frame.data).decode(), "mimeType": "image/png"},
        ])

    async def read(self, app, window=None):
        self.windows.append(window)
        return await self.looks(app, window)

    def recognize(self, image):
        """The scene's lines where they are drawn, in the picture's pixels (the window's part, no rulers)."""
        scene = self.read_scene
        assert image.size == scene.get("size", SIZE)
        self.recognised += 1
        if self.ocr_fails_after is not None and self.recognised > self.ocr_fails_after:
            raise RuntimeError("the engine stopped")
        return {"source": "linuxRapidOCR", "status": "complete", "language": None, "truncated": False,
                "lines": [{"text": text, "rect": {"x": x - 20, "y": y - 6, "width": 40, "height": 12}}
                          for text, x, y in scene.get("lines", ())]}


def test_on_linux_it_clicks_with_the_text_read_by_the_bridge():
    desk = LinuxDesk(moving(6))
    done = go(loop(desk), most=5)
    assert done.clicks == 5 and desk.recognised >= 2


def test_on_linux_new_words_in_the_area_stop_it_and_a_changing_score_does_not():
    desk = LinuxDesk([{"lit": (2, 3), "lines": [("Score 0", 200, 410)]}, {"lit": (4, 4), "lines": [("Score 1", 200, 410)]},
                      {"lit": (5, 1), "lines": [("Score 2", 200, 410)]},
                      {"lit": (6, 2), "lines": [("Score 3", 200, 410), ("Game over", 260, 300)]}])
    done = go(loop(desk))
    assert done.ended == "new_text" and done.clicks == 2 and "'game over'" in done.text


def test_on_linux_a_text_recognition_that_fails_is_never_taken_for_no_words():
    desk = LinuxDesk(moving(10), ocr_fails_after=2)
    done = go(loop(desk))
    assert done.ended != "max_clicks" and done.clicks <= 1
    assert "text recognition failed" in done.text


def test_on_linux_new_words_are_found_by_the_background_read_while_frames_come_from_the_stream():
    desk = LinuxDesk([{"lit": (2, 3)}] * 2 + [{"lit": (2, 3), "lines": (("Game over", 260, 260),)}], click_takes=0.3)
    stream = Stream(desk, [{"lit": (2, 3)}] + moving(40, start=3))
    done = go(loop(desk, frames=stream.open))
    assert done.ended == "new_text" and "game over" in done.text and stream.closed


class CoveredStream(Stream):
    """The X11 helper's word for a window with another one over it (``screen_stream.window_change``)."""

    def window_change(self):
        return "another window is over it" if self.calls >= self.change_after else None


def test_on_linux_a_window_over_the_target_ends_it_before_the_next_click():
    desk = LinuxDesk([{"lit": (2, 3)}])
    stream = CoveredStream(desk, [{"lit": (2, 3)}] + moving(6, start=3), change_after=3)
    done = go(loop(desk, frames=stream.open))
    assert done.ended == "window_changed" and "another window is over it" in done.text and stream.closed
    assert done.clicks == 3


def test_on_linux_a_frame_older_than_max_age_is_not_clicked():
    desk = LinuxDesk([{"lit": (2, 3)}])
    stream = Stream(desk, [{"lit": (2, 3)}] + moving(6, start=3), age=MAX_AGE + 0.05)
    done = go(loop(desk, frames=stream.open))
    assert done.ended == "too_slow" and clicked(desk) == [at(2, 3)]


def test_on_linux_your_input_stops_it():
    moved = []
    desk = LinuxDesk(moving(10))
    done = go(loop(desk, hands=Hands(after=2), moved=lambda: moved.append(1)))
    assert done.ended == "user_input" and done.clicks == 2 and moved == [1]
