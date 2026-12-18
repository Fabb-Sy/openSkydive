import base64
from io import BytesIO
from types import SimpleNamespace

from PIL import Image

from openskydive_bridge.window_frames import DeliveredFrames, frame_from_result, image_code

CAPTION = (
    "Image 1.1\nImage: window 300x200 px\nWindow 0: \"Calculator\", App: Calculator\n"
    "Displayed pixels from top-left (x right, y down).\n"
    "Window state (independent samples during capture): onScreen=true; ownerForeground=false."
)


def png(width=300, height=200) -> bytes:
    out = BytesIO()
    Image.new("RGB", (width, height), (9, 9, 9)).save(out, "PNG")
    return out.getvalue()


def text(value):
    """As the driver sends it: an MCP text block (``Image <id>`` then the caption)."""
    from mcp.types import TextContent

    return TextContent(type="text", text=value)


def image(data: bytes, image_id="1.1"):
    """As the driver sends it (interface_adapter/mcp/runtime.py): PNG, with its id in ``_meta``."""
    from mcp.types import ImageContent

    return ImageContent.model_validate({"type": "image", "mimeType": "image/png", "data": base64.b64encode(data).decode(),
                                        "_meta": {"computer-use": {"imageId": image_id, "caption": "Image: window"}}})


def result(*blocks, error=False):
    from mcp.types import CallToolResult

    return CallToolResult(content=list(blocks), isError=error)


class Connection:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    async def call(self, name, arguments):
        self.calls.append((name, arguments))
        return self.reply


class Bridge:
    def __init__(self, note=None):
        self.note = note
        self.asked = []

    async def __call__(self, title, code):
        self.asked.append((title, code))
        return self.note


def test_a_window_picture_and_its_facts_are_read_from_the_reply():
    frame = frame_from_result(result(text(CAPTION), image(png())), 12.5)
    assert (frame.width, frame.height, frame.taken_at) == (300, 200, 12.5)
    assert frame.on_screen is True and frame.points_usable
    # The delivered picture is the window's 236x162 px and the driver's rulers (64 right, 38 below).
    assert frame.margins == (64, 38) and frame.content == (236, 162)
    assert frame.holds(0, 0) and frame.holds(235.5, 161) and not frame.holds(-1, 5)
    assert not frame.holds(236, 10) and not frame.holds(10, 162) and not frame.holds(299, 199)  # on a ruler


def test_a_real_delivery_is_the_window_and_the_rulers():
    """Line 4's Linux run: a 1280x800 window delivered by the driver at 8f79c0b as 1344x838 px."""
    frame = frame_from_result(result(text(CAPTION.replace("300x200", "1344x838")), image(png(1344, 838))), 0)
    assert frame.content == (1280, 800) and frame.holds(1279, 799) and not frame.holds(1300, 400)


def test_the_size_comes_from_the_picture_itself_before_the_caption():
    frame = frame_from_result(result(text(CAPTION), image(png(320, 240))), 0)
    assert (frame.width, frame.height) == (320, 240)


def test_on_screen_unknown_or_missing_is_none():
    unknown = CAPTION.replace("onScreen=true", "onScreen=unknown")
    assert frame_from_result(result(text(unknown), image(png())), 0).on_screen is None
    assert frame_from_result(result(image(png())), 0).on_screen is None
    hidden = CAPTION.replace("onScreen=true", "onScreen=false")
    assert frame_from_result(result(text(hidden), image(png())), 0).on_screen is False


def test_a_stale_mapping_marks_points_unusable():
    stale = CAPTION + "\nCoordinate mapping: stale."
    assert not frame_from_result(result(text(stale), image(png())), 0).points_usable


def test_dict_blocks_are_read_too():
    reply = SimpleNamespace(content=[{"type": "text", "text": CAPTION},
                                     {"type": "image", "data": base64.b64encode(png()).decode()}], isError=False)
    assert frame_from_result(reply, 0).width == 300


def test_no_picture_an_error_or_bad_data_gives_a_reason_not_a_frame():
    assert frame_from_result(result(text("Tree only")), 0) == "the driver gave no picture of the app's window: Tree only"
    assert frame_from_result(result(text("No such app"), error=True), 0).startswith("could not read the app's window")
    bad = SimpleNamespace(type="image", data="%%%")
    assert frame_from_result(SimpleNamespace(content=[bad]), 0) == "the driver's picture could not be decoded"
    jpeg_without_size = SimpleNamespace(type="image", data=base64.b64encode(b"\xff\xd8junk").decode())
    assert frame_from_result(SimpleNamespace(content=[jpeg_without_size]), 0) == "the driver's picture has no size"


async def test_a_read_is_asked_about_first_and_runs_through_the_connection():
    connection, bridge = Connection(result(text(CAPTION), image(png()))), Bridge()
    frame = await DeliveredFrames(connection.call, bridge, clock=lambda: 7.0).latest("Calculator")
    code = 'computer.app("Calculator").read(view="image")'
    assert image_code("Calculator") == code
    assert bridge.asked == [("Look at the app", code)]
    assert connection.calls == [("computer_use", {"title": "Look at the app", "code": code})]
    assert frame.taken_at == 7.0


async def test_a_refused_read_does_not_reach_the_driver():
    connection, bridge = Connection(result(image(png()))), Bridge("Paused")
    assert await DeliveredFrames(connection.call, bridge).latest("Calculator") == "Paused"
    assert connection.calls == []


def test_the_drivers_id_for_the_picture_is_kept():
    assert frame_from_result(result(text(CAPTION), image(png(), "4.2")), 0).image_id == "4.2"
    plain = SimpleNamespace(content=[SimpleNamespace(type="text", text=CAPTION),
                                     SimpleNamespace(type="image", data=base64.b64encode(png()).decode())])
    assert frame_from_result(plain, 0).image_id is None


def test_more_than_one_picture_is_a_reason_not_a_guess():
    reply = result(text(CAPTION), image(png(), "1.1"), text(CAPTION.replace("1.1", "1.2")), image(png(), "1.2"))
    found = frame_from_result(reply, 0)
    assert isinstance(found, str) and "2 pictures" in found


def test_pictures_that_are_not_of_a_window_have_no_usable_points():
    overview = ("Image 1.1\nImage: app overview 300x200 px; coordinate mapping=unavailable.\n"
                "Displayed pixels from top-left (x right, y down).\n")
    unknown = "Image 1.1\nImage: 300x200 px; source unknown; coordinate mapping=unavailable.\n"
    desktop = "Image 1.1\nImage: desktop 300x200 px\nDisplayed pixels from top-left (x right, y down)."
    for caption in (overview, unknown, desktop):
        assert not frame_from_result(result(text(caption), image(png())), 0).points_usable
    assert frame_from_result(result(text(CAPTION), image(png())), 0).points_usable


def test_a_deferred_picture_is_a_reason():
    found = frame_from_result(result(text("Image: deferred (MCP output budget); read again.")), 0)
    assert isinstance(found, str) and "no picture" in found


def test_a_window_title_can_only_make_the_picture_less_usable():
    """Review 4, N8: the caption carries the app's own title; what it says must not hide the driver's fields."""
    titled = CAPTION.replace('"Calculator"', '"onScreen=true"').replace("onScreen=true;", "onScreen=false;")
    assert frame_from_result(result(text(titled), image(png())), 0).on_screen is False
    claims_off = CAPTION.replace('"Calculator"', '"onScreen=false"')
    assert frame_from_result(result(text(claims_off), image(png())), 0).on_screen is False  # cautious, not usable
    stale_title = CAPTION.replace('"Calculator"', '"Coordinate mapping: stale."')
    assert not frame_from_result(result(text(stale_title), image(png())), 0).points_usable


async def test_a_read_that_fails_or_does_not_answer_is_a_reason_not_a_frame():
    """Review 4, N3: no read of a window waits for ever or raises into its caller."""
    import asyncio

    async def broken(name, arguments):
        raise ConnectionError("gone")

    async def hangs(name, arguments):
        await asyncio.Event().wait()

    assert await DeliveredFrames(broken, Bridge()).latest("Calculator") == (
        "could not read the app's window (ConnectionError)")
    answer = await DeliveredFrames(hangs, Bridge(), timeout=0.01).latest("Calculator")
    assert answer == "the driver did not answer with the app's window within 0.01 s"


def test_the_window_title_stops_before_the_apps_name_quoted_or_not():
    from openskydive_bridge.window_frames import window_of

    linux = ('Window 0: "OSD probe", App: "Google Chrome for Testing"; '
             "computer.app('application:7d2d').read(window=0).")
    assert window_of(linux) == (0, "OSD probe")
    assert window_of('Window 0: "Board", App: Board') == (0, "Board")
    assert window_of('Window 2: "He said "hi", App: X", App: "Y"') == (2, 'He said "hi", App: X')
    assert window_of('Window 1: "Plain"') == (1, "Plain")
    assert window_of('Window 3 (minimized)') == (3, "")
