"""area_stream: which window the stream is of (exactly one, never a guess), and its frames as window pictures."""

from types import SimpleNamespace

from PIL import Image

from openskydive_bridge import area_stream, screen_stream
from openskydive_bridge.area_stream import DELIVERY, WindowStream, app_of, match_window, open_window_stream


def window(id=1, app="Board", title="Board", width=600, height=500, x=10, y=20, layer=0, on_screen=True):
    return {"id": id, "pid": 9, "app": app, "title": title, "layer": layer, "on_screen": on_screen, "x": x, "y": y,
            "width": width, "height": height}


def test_the_app_is_read_from_the_drivers_caption():
    assert app_of('Window 0: "Board", App: Board') == "Board"
    assert app_of('Window 2: "a, b", App: Google Chrome') == "Google Chrome"
    # The driver as it is: the app quoted, the caption followed by the window's recognised text (seen on the desktop).
    real = 'Image 1.1\nWindow 0: "OSD click rerun area ddf160", App: "Google Chrome"; ...\nOSD_POINT_CHECK [["x"]]\n'
    assert app_of(real) == "Google Chrome"
    assert app_of('OSD_POINT_CHECK [["App: Evil"]]\nWindow 0: "T", App: "Board"') == "Board"  # not the text
    assert app_of('Image 1.1\nApp: "Google Chrome".\nWindow 0: "T" (not expanded); window=0\n') == "Google Chrome"
    assert app_of("Window 0") is None


def test_exactly_one_window_of_the_app_with_the_title_and_size_is_taken_never_a_guess():
    assert match_window([window(), window(id=2, title="Other")], "board", "Board", (600, 500)) == (window(), 1.0)
    assert "2 windows" in match_window([window(), window(id=2, x=50)], "Board", "Board", (600, 500))
    # Titles that cannot be read (empty): app and size alone, still exactly one.
    unread = [window(title=""), window(id=2, title="", width=640)]
    assert match_window(unread, "Board", "Board", (600, 500))[0]["id"] == 1
    assert "2 windows" in match_window([window(title=""), window(id=2, title="")], "Board", "Board", (600, 500))
    for others in ([window(width=640)], [window(app="Other")], [window(layer=3)], [window(on_screen=False)], []):
        assert "no on-screen window" in match_window(others, "Board", "Board", (600, 500)), others
    # A window larger than the driver's picture limit comes smaller: matched at that scale.
    found, scale = match_window([window(width=3000, height=2000)], "Board", "Board", (1500, 1000))
    assert found["id"] == 1 and scale == 0.5


class Frames:
    def __init__(self, frames, fail=None):
        self.frames, self.fail, self.closed, self.change = list(frames), fail, False, None

    def wait_newer(self, seq, timeout=None):
        if self.fail:
            raise screen_stream.ScreenStreamError(self.fail)
        return self.frames.pop(0) if self.frames else None

    def window_change(self):
        return self.change

    def close(self):
        self.closed = True


def frame(size, seq=1, arrival=1_000_000_000, window=None):
    image = Image.new("RGB", size, (1, 2, 3))
    return SimpleNamespace(image=lambda: image, seq=seq, arrival_ns=arrival, window=window)


def test_a_frame_is_handed_out_at_the_window_pictures_size_with_its_time():
    source = WindowStream(Frames([frame((600, 500)), frame((601, 499), seq=2), frame((640, 500), seq=3)]),
                          (600, 500), now_ns=lambda: 1_250_000_000, monotonic=lambda: 100.0)
    shot = source.next(0, 0.1)
    # got 0.25 s before it was handed out, less one refresh for the delivery the helper cannot see
    assert shot.image.size == (600, 500) and shot.seq == 1 and abs(shot.got_at - (100.0 - 0.25 - DELIVERY)) < 1e-9
    assert abs(shot.age(now=101.0) - (1.25 + DELIVERY)) < 1e-9
    assert source.next(1, 0.1).image.size == (600, 500)  # a px of rounding is made good
    assert "not the window's 600x500" in source.next(2, 0.1)
    assert source.next(3, 0.1) is None  # a still screen


def test_a_frame_taken_while_the_window_was_elsewhere_is_not_handed_out():
    start = screen_stream.Window(10, 20, 600, 500, 0)
    frames = Frames([frame((600, 500), window=screen_stream.Window(30, 20, 600, 500, 0)),
                     frame((600, 500), seq=2, window=start)])
    frames.start_window = start
    source = WindowStream(frames, (600, 500))
    assert "a frame was taken after this: the window moved" in source.next(0, 0.1)
    assert source.next(1, 0.1).seq == 2


def test_a_stopped_stream_says_why():
    assert "the screen stream stopped: display gone" == WindowStream(Frames([], fail="display gone"), (1, 1)).next(0, 1)


class Module:
    ScreenStreamError = screen_stream.ScreenStreamError

    def __init__(self, windows, offered=None, fail=None):
        self.windows, self._offered, self.fail, self.started = windows, offered, fail, []

    def offered(self):
        return self._offered

    def list_windows(self):
        return self.windows

    def ScreenStream(self, **options):  # noqa: N802 - stands in for the class
        module = self

        class Stream(Frames):
            def start(self):
                if module.fail:
                    raise screen_stream.ScreenRecordingPermission(module.fail)
                module.started.append(options)
                return self

        return Stream([])


def test_the_stream_is_started_on_the_window_at_the_drivers_scale_with_its_area_watched_or_not_at_all():
    own = "dev.thinkflowlab.openskydive"
    module = Module([window()])
    caption = 'Window 0: "Board", App: Board'
    opened = open_window_stream(caption, "Board", (600, 500), (100, 50, 300, 250), module=module)
    assert isinstance(opened, WindowStream) and area_stream.MODE == "window"
    # its own pixels; the area in screen points, for the windows over it
    assert module.started == [{"region": None, "window_id": 1, "scale": 1.0, "front_own": own,
                               "cover_area": (110, 70, 200, 200), "cover_own": own,
                               "cover_pass": ("openSkydive ring", "openSkydive ink")}]
    module = Module([window()])
    open_window_stream(caption, "Board", (600, 500), module=module, mode="region")
    assert module.started == [{"region": (10, 20, 600, 500), "window_id": 1, "scale": 1.0, "front_own": own,
                               "cover_area": (10.0, 20.0, 600.0, 500.0), "cover_own": own,
                               "cover_pass": ("openSkydive ring", "openSkydive ink")}]  # no area: the window
    assert open_window_stream(caption, "Board", (600, 500), module=Module([], offered="not macOS")) == "not macOS"
    assert "no on-screen window" in open_window_stream(caption, "Board", (600, 500), module=Module([]))
    assert "does not name its app" in open_window_stream("Window 0", "Board", (600, 500), module=Module([window()]))
    refused = open_window_stream(caption, "Board", (600, 500), module=Module([window()], fail="no Screen Recording"))
    assert refused.startswith("the screen stream could not start") and "Screen Recording" in refused


def test_the_area_is_watched_in_screen_points_at_the_drivers_scale():
    from openskydive_bridge.area_stream import cover_area

    assert cover_area(window(), 1.0, (100, 50, 300, 250)) == (110, 70, 200, 200)
    big = window(width=3000, height=2000)  # the driver's picture at half its points
    assert cover_area(big, 0.5, (100, 50, 300, 250)) == (210, 120, 400, 400)
    assert cover_area(big, 0.5, None) == (10.0, 20.0, 3000.0, 2000.0)


def test_with_a_stale_cover_read_the_system_is_asked_with_cover_wait():
    from openskydive_bridge.area_stream import COVER_WAIT

    asked = []
    module = Module([window()])

    def read_cover(window_id, area, own, timeout, passes):
        asked.append((window_id, area, own, timeout, passes))
        return screen_stream.Cover(screen_stream.COVER_CLEAR, 0)

    module.read_cover = read_cover
    opened = open_window_stream('Window 0: "Board", App: Board', "Board", (600, 500), (100, 50, 300, 250),
                                module=module)
    assert opened.cover()[:2] == (True, None)  # the stand-in stream publishes nothing: the system is asked
    assert asked == [(1, (110, 70, 200, 200), "dev.thinkflowlab.openskydive", COVER_WAIT,
                      ("openSkydive ring", "openSkydive ink"))]


def test_what_is_over_the_area_comes_from_the_helper_only_while_its_read_is_current():
    """``cover``: the helper's read if at most COVER_GAP old, with its age; otherwise the system once more; with no
    answer from it, not known (the loop stops). Covered, or the area off the display, is said either way; a window
    not on screen is not known; nothing is ever taken for clear that was not read as clear."""
    import subprocess

    from openskydive_bridge.area_stream import COVER_GAP

    now = [2_000_000_000]
    fresh, stale = now[0] - 20_000_000, now[0] - int((COVER_GAP + 0.01) * 1e9)
    frames, asks = Frames([]), []
    cover = screen_stream.Cover

    def ask():
        asks.append(1)
        now[0] += 30_000_000  # the helper run once: 30 ms
        if isinstance(answer[0], BaseException):
            raise answer[0]
        return answer[0]

    answer = [cover(screen_stream.COVER_CLEAR, now[0])]
    source = WindowStream(frames, (600, 500), now_ns=lambda: now[0], monotonic=lambda: 100.0, ask_cover=ask)
    frames.cover = lambda: frames.latest
    frames.latest = cover(screen_stream.COVER_CLEAR, fresh)
    assert source.cover() == (True, None, 0.02) and not asks
    frames.latest = cover(screen_stream.COVER_COVERED, fresh, 1, 7, 8)
    assert source.cover()[:2] == (True, "another window is over the area (window 7 of process 8)") and not asks
    frames.latest = cover(screen_stream.COVER_OFF_DISPLAY, fresh)
    assert source.cover()[:2] == (True, "the area is not all on one display")
    frames.latest = cover(screen_stream.COVER_NO_WINDOW, fresh)
    assert source.cover()[:2] == (False, "the window was not on screen, so what is over the area cannot be told")
    for latest in (cover(screen_stream.COVER_CLEAR, stale), None,
                   cover(screen_stream.COVER_CLEAR, now[0] + 5_000_000)):  # stale, none yet, from ahead
        frames.latest = latest
        asks.clear()
        known, why, age = source.cover()
        assert (known, why) == (True, None) and asks == [1] and abs(age - 0.03) < 1e-9, latest  # its own age
        stale, fresh = stale + 30_000_000, fresh + 30_000_000
    frames.latest = cover(screen_stream.COVER_CLEAR, stale)
    answer[0] = cover(screen_stream.COVER_COVERED, now[0], 2, 7, 8)
    assert source.cover()[0] is True and "window 7" in source.cover()[1]
    answer[0] = cover(screen_stream.COVER_NO_WINDOW, now[0])
    assert source.cover()[0] is False
    for error in (screen_stream.ScreenStreamError("x"), subprocess.TimeoutExpired("helper", 0.5), OSError("x")):
        answer[0] = error
        known, why, _ = source.cover()
        assert not known and type(error).__name__ in why  # not known: never "nothing over it"

    def torn():  # the helper's lock never settled: ScreenStream.cover gives up
        raise screen_stream.ScreenStreamError("could not read the helper's windows over the area")

    frames.cover = torn
    answer[0] = cover(screen_stream.COVER_COVERED, now[0], 1, 7, 8)
    asks.clear()
    assert source.cover()[:2] == (True, "another window is over the area (window 7 of process 8)") and asks == [1]
    assert WindowStream(Frames([]), (600, 500)).cover() == (False, "the windows over the area were not read", 0.0)


def test_only_openSkydives_click_through_overlays_are_left_out_and_they_are_the_apps_own():
    """The titles left out are those of the windows app.rs keeps click-through (the ring's strips, the ink); the
    bar, the questions and the mascot take clicks and are not among them."""
    import re
    from pathlib import Path

    from openskydive_bridge.area_stream import OVERLAY_TITLES

    app = (Path(__file__).resolve().parents[2] / "src-tauri" / "src" / "app.rs").read_text()
    titles = set(re.findall(r'\.title\("([^"]+)"\)', app))
    assert set(OVERLAY_TITLES) <= set(titles), titles
    for title in ("openSkydive", "openSkydive mascot", "openSkydive Settings", "Welcome to openSkydive"):
        assert title in titles and title not in OVERLAY_TITLES
    assert re.search(r'title\("openSkydive ring"\)[\s\S]{0,800}?keep_click_through\(&strip\)', app)
    assert re.search(r'let ink = ink\.as_ref\(\)\.window\(\);[\s\S]{0,200}?keep_click_through\(&ink\)', app)


def test_a_still_frame_is_handed_out_again_only_on_the_streams_own_recent_confirmation_of_it():
    """``again``: only the helper's record of a complete or idle ScreenCaptureKit callback for this very frame, at most
    CONFIRM_GAP old, the window where it was; timed at that callback, less DELIVERY."""
    from openskydive_bridge.area_stream import CONFIRM_GAP

    now = [1_250_000_000]
    frames = Frames([frame((600, 500), seq=4)])
    frames.confirmed = lambda: frames.latest
    frames.latest = screen_stream.Confirmed(4, 1_230_000_000, 7)  # 20 ms before now
    source = WindowStream(frames, (600, 500), now_ns=lambda: now[0], monotonic=lambda: 100.0)
    assert source.again(4) is None  # nothing handed out yet
    shot = source.next(0, 0.1)
    again = source.again(4)
    assert again.image is shot.image and again.seq == 4 and abs(again.got_at - (100.0 - 0.02 - DELIVERY)) < 1e-9
    assert source.again(3) is None  # not the newest handed out
    frames.latest = screen_stream.Confirmed(5, 1_240_000_000, 7)  # a newer frame came: the screen changed
    assert source.again(4) is None
    frames.latest = screen_stream.Confirmed(4, now[0] - int((CONFIRM_GAP + 0.01) * 1e9), 7)  # callbacks stopped
    assert source.again(4) is None
    frames.latest = None  # no callback yet
    assert source.again(4) is None
    frames.latest = screen_stream.Confirmed(4, 1_240_000_000, 7)
    frames.change = "the window moved"
    assert source.again(4) is None
    frames.change = None
    assert source.again(4) is not None

    def broken():
        raise screen_stream.ScreenStreamError("closed")

    frames.confirmed = broken
    assert source.again(4) is None
    del frames.confirmed  # a stream that keeps no confirmations
    assert source.again(4) is None


def test_the_app_in_front_comes_from_the_helper_only_while_its_answer_is_current():
    """``front``: as foreground.MacForeground.front (the pid; None for openSkydive's own bar or none), from the
    helper's read if at most FRONT_GAP old; otherwise not known, and the loop asks the system."""
    from openskydive_bridge.area_stream import FRONT_GAP

    now = 2_000_000_000
    frames = Frames([])
    source = WindowStream(frames, (600, 500), now_ns=lambda: now, monotonic=lambda: 100.0)
    assert source.front() == (False, None)  # a stream that does not publish it
    frames.front = lambda: frames.latest
    frames.latest = None
    assert source.front() == (False, None)  # no read yet
    frames.latest = screen_stream.FrontApp(77, now - 20_000_000, False)
    assert source.front() == (True, 77)
    frames.latest = screen_stream.FrontApp(77, now - 20_000_000, True)
    assert source.front() == (True, None)  # openSkydive's own bar: None, as MacForeground gives
    frames.latest = screen_stream.FrontApp(0, now - 20_000_000, False)
    assert source.front() == (True, None)  # no app in front
    frames.latest = screen_stream.FrontApp(77, now - int((FRONT_GAP + 0.01) * 1e9), False)
    assert source.front() == (False, None)  # the helper stopped reading it

    def broken():
        raise screen_stream.ScreenStreamError("closed")

    frames.front = broken
    assert source.front() == (False, None)
