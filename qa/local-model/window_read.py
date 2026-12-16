"""a) Reading an app's window as a picture through the driver: read only, about 2 minutes.

What it opens: one Chrome window of its own throwaway profile, on a local page (pages/animate.html);
it comes to the front once when it opens. Nothing is clicked or typed; the user's windows are only
covered, not touched. It closes the window and deletes the profile at the end.

What it measures and judges:
1. caption: every read of the window answers with a PNG whose size matches the caption, and a
   caption with ``onScreen`` and a usable coordinate mapping (window_frames.frame_from_result).
2. redelivery: two reads with nothing changed in between both bring a picture (region_change and
   locate need one each time), and the two are the same pixels.
3. covered: the window's picture while another window covers it is still the page (the blue square
   is found by colour), not what covers it. Uses a second throwaway Chrome window placed on top.
4. preview: the driver's preview stream (resource computer-use-preview://session/frame) for the same
   window: frames per second while the page animates and while it is still, and the frame size
   against the delivered picture. Pass: at least 10 frames per second while animating (PR #6's
   loop ran at 10 Hz).
5. text_check: locate's check of a point (point_check) on the page's two words, each on an orange
   patch: one near the top-left, one at the bottom-right corner, where taking the rulers for part
   of the window (review 3, N4) is off the most. The patch's middle is found in the delivered
   picture by its colour (this script's own reading, not the driver's); the check must give the
   word there. A point on the right ruler must come back as not checked. Records the picture's
   size, its margins and the capture's size (on Retina the capture is larger). Needs the driver's
   text recognition (macOS Vision, Windows OCR); on Linux it records "unchecked" and fails.
Also recorded: each read's duration (no threshold; locate and region_change pay it per picture).

Usage: bridge/.venv/bin/python qa/local-model/window_read.py --real   (or --dry-run)
"""

import asyncio
import base64
import json
import secrets
import sys
import time
from types import SimpleNamespace

import common

FRAME_URI = "computer-use-preview://session/frame"
READS = 10
PREVIEW_SECONDS = 5.0
MIN_FPS = 10.0



async def clean_up(steps) -> None:
    """Close what was opened, last first, each even if another fails."""
    for step in reversed(steps):
        try:
            done = step()
            if asyncio.iscoroutine(done):
                await done
        except Exception as error:  # noqa: BLE001 - clean up the rest
            print("cleanup:", type(error).__name__, error, file=sys.stderr)

async def read_picture(call, app: str):
    from openskydive_bridge.window_frames import frame_from_result, image_code

    code = image_code(app)
    started = time.monotonic()
    result = await call("computer_use", {"title": "Look at the app", "code": code})
    return frame_from_result(result, time.monotonic()), (time.monotonic() - started) * 1000


async def read_parts(call, app) -> dict:
    """Where one read's time goes, as far as it can be told from outside the driver (the driver is not changed).

    call_only: a call that runs ``print(1)``: the connection and the driver's code runner.
    app_lookup: a call that only finds the app: the above plus the driver's lookup.
    read_image: the whole read. Its excess over app_lookup is the driver's capture, PNG encoding and the base64
    picture's transfer, which cannot be split further from here; the picture's size is recorded for the transfer.
    b64_decode and png_decode: this side's work on the reply.
    """
    import base64

    from openskydive_bridge.pixels import decode
    from openskydive_bridge.window_frames import app_handle, image_code

    times: dict[str, list] = {"call_only": [], "app_lookup": [], "read_image": [], "b64_decode": [], "png_decode": []}
    base64_chars, png_bytes = [], []

    async def timed(key, code):
        started = time.monotonic()
        result = await call("computer_use", {"title": "Time a read", "code": code})
        times[key].append((time.monotonic() - started) * 1000)
        return result

    for _ in range(READS):
        await timed("call_only", "print(1)")
        await timed("app_lookup", f"print(bool({app_handle(app)}))")
        result = await timed("read_image", image_code(app))
        images = [b for b in getattr(result, "content", None) or [] if getattr(b, "type", None) == "image"]
        if not images:
            continue
        data = images[0].data
        base64_chars.append(len(data))
        started = time.monotonic()
        raw = base64.b64decode(data)
        times["b64_decode"].append((time.monotonic() - started) * 1000)
        png_bytes.append(len(raw))
        started = time.monotonic()
        decode(raw).load()
        times["png_decode"].append((time.monotonic() - started) * 1000)
    parts = {key: common.percentiles(values) for key, values in times.items()}
    p50 = {key: value.get("p50") for key, value in parts.items()}
    return {"ms": parts, "base64_chars": common.percentiles(base64_chars), "png_bytes": common.percentiles(png_bytes),
            "p50_split": {"connection_and_runner": p50["call_only"],
                          "app_lookup": None if None in (p50["app_lookup"], p50["call_only"])
                          else round(p50["app_lookup"] - p50["call_only"], 1),
                          "capture_encode_transfer": None if None in (p50["read_image"], p50["app_lookup"])
                          else round(p50["read_image"] - p50["app_lookup"], 1),
                          "b64_decode": p50["b64_decode"], "png_decode": p50["png_decode"]}}


def blue_share(frame) -> float:
    from openskydive_bridge.pixels import decode

    image = decode(frame.data).convert("RGB")
    small = image.resize((max(1, image.width // 4), max(1, image.height // 4)))
    raw = small.tobytes()
    pixels = [raw[i:i + 3] for i in range(0, len(raw), 3)]
    return sum(1 for r, g, b in pixels if b > 200 and r < 90 and 80 < g < 140) / max(1, len(pixels))


async def preview_rate(read_resource, seconds: float) -> dict:
    """Distinct frames seen in ``seconds``, reading the latest frame as fast as the stream gives them."""
    sequences, sizes, last = [], set(), None
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        answer = await read_resource(FRAME_URI + (f"?after={last}" if last is not None else ""))
        frame = json.loads(answer.contents[0].text)
        if frame.get("available") and frame.get("image") and frame["sequence"] != last:
            last = frame["sequence"]
            sequences.append(time.monotonic())
            sizes.add(_jpeg_size(base64.b64decode(frame["image"])))
        await asyncio.sleep(0.005)
    return {"frames": len(sequences), "fps": round(len(sequences) / seconds, 2), "sizes": sorted(map(list, sizes))}


def _jpeg_size(data: bytes):
    from PIL import Image
    from io import BytesIO

    with Image.open(BytesIO(data)) as image:
        return image.size


async def run(args) -> dict:
    title = f"OSD window-read {secrets.token_hex(3)}"
    if args.dry_run:
        stand_in = StandIn(title)
        call, read_resource, cover = stand_in.call, stand_in.read_resource, stand_in.cover
        server, app = stand_in, "Google Chrome"
        cleanup = []
    else:
        connection = await common.real_driver()
        cleanup = [connection.close]
        try:  # what is opened so far is closed if setting up fails (our_window raises when it cannot tell)
            call = connection.call
            read_resource = connection.session.read_resource
            await common.none_titled(call, title)
            server = common.PageServer({"animate": False})
            cleanup.append(server.close)
            window = common.ChromeWindow(server.url + "animate.html", title)
            cleanup.append(window.close)
            time.sleep(3)  # let the window open and draw
            app = await common.our_window(call, title)
        except BaseException:
            await clean_up(cleanup)
            raise

        def cover(on: bool):
            if on:
                cover.window = common.ChromeWindow(server.url + "animate.html", "cover", position=(60, 40),
                                                   size=(800, 640))
                time.sleep(3)
            elif getattr(cover, "window", None):
                cover.window.close()

    measured: dict = {"title": title, "app": app}
    try:
        measured["front_before"] = None if args.dry_run else common.front_app()
        frames, times = [], []
        for _ in range(READS):
            frame, ms = await read_picture(call, app)
            frames.append(frame)
            times.append(ms)
        measured["read_ms"] = common.percentiles(times)
        captions = [f for f in frames if not isinstance(f, str)]
        measured["caption"] = {
            "pictures": len(captions),
            "on_screen": [f.on_screen for f in captions],
            "points_usable": [f.points_usable for f in captions],
            "sizes": sorted({(f.width, f.height) for f in captions}),
            "first_caption": captions[0].caption if captions else (frames[0] if frames else None),
        }
        same = None
        if len(captions) >= 2:
            from openskydive_bridge.pixels import compare, decode

            same = not compare(decode(captions[-2].data), decode(captions[-1].data)).changed
        measured["redelivery"] = {"pictures": len(captions), "of": READS, "last_two_same_pixels": same}
        measured["read_parts"] = await read_parts(call, app)
        measured["text_check"] = await text_check(call, app)  # before the square moves: it starts top-left

        cover(True)
        covered, _ = await read_picture(call, app)
        cover(False)
        measured["covered"] = {"picture": not isinstance(covered, str),
                               "blue_share": None if isinstance(covered, str) else round(blue_share(covered), 4),
                               "on_screen": None if isinstance(covered, str) else covered.on_screen}

        server.set(animate=True)
        await read_picture(call, app)  # select the window for the preview stream
        moving = await preview_rate(read_resource, PREVIEW_SECONDS)
        server.set(animate=False)
        still = await preview_rate(read_resource, 2.0)
        measured["preview"] = {"animating": moving, "still": still,
                               "delivered_size": [captions[0].width, captions[0].height] if captions else None}
        measured["front_after"] = None if args.dry_run else common.front_app()
    finally:
        await clean_up(cleanup)

    caption_ok = measured["caption"]["pictures"] == READS and all(
        on is not None for on in measured["caption"]["on_screen"]) and all(measured["caption"]["points_usable"])
    fps = measured["preview"]["animating"]["fps"]
    checks = {
        "caption": common.check(caption_ok, f"{measured['caption']['pictures']}/{READS} reads had a picture with "
                                            "size, onScreen and a usable mapping"),
        "redelivery": common.check(measured["redelivery"]["pictures"] == READS and
                                   measured["redelivery"]["last_two_same_pixels"] is True,
                                   f"unchanged window: {measured['redelivery']['pictures']}/{READS} pictures, "
                                   f"same pixels: {measured['redelivery']['last_two_same_pixels']}"),
        "covered": common.check(measured["covered"]["picture"] and (measured["covered"]["blue_share"] or 0) > 0.001,
                                f"covered window's picture shows the page: blue share {measured['covered']['blue_share']}"),
        "preview": common.check(fps >= MIN_FPS, f"{fps} frames/s while animating (need >= {MIN_FPS:g}); "
                                                f"{measured['preview']['still']['fps']} while still; one read, p50 ms: "
                                                f"{measured['read_parts']['p50_split']}"),
        "text_check": text_check_verdict(measured["text_check"]),
    }
    return {"measured": measured, "checks": checks}


WORDS = {"first": "Juniper", "corner": "Quokka"}


def orange_patches(frame) -> dict:
    """The middle of each orange patch in the delivered picture, by colour: left one is first, right one corner."""
    from openskydive_bridge.pixels import decode

    image = decode(frame.data).convert("RGB")
    width, height = frame.content
    raw, found = image.tobytes(), {}
    for x0, x1, name in ((0, width // 2, "first"), (width // 2, width, "corner")):
        xs, ys = [], []
        for y in range(0, height, 2):
            row = y * image.width * 3
            for x in range(x0, x1, 2):
                r, g, b = raw[row + 3 * x], raw[row + 3 * x + 1], raw[row + 3 * x + 2]
                if r > 215 and 100 < g < 180 and b < 90:
                    xs.append(x)
                    ys.append(y)
        found[name] = None if len(xs) < 20 else [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2]
    return found


async def text_check(call, app: str) -> dict:
    from openskydive_bridge.point_check import check_code, content_of, new_mark, parse, text_at

    frame, _ = await read_picture(call, app)
    if isinstance(frame, str):
        return {"error": frame}
    mark = new_mark()
    result = await call("computer_use", {"title": "Check the point", "code": check_code(app, mark)})
    found = None if getattr(result, "isError", False) else parse(result, mark)
    if found is None:
        return {"error": "the check's line was not in the driver's reply"}
    source = found.get("source")
    out = {"delivered": [frame.width, frame.height], "margins": list(frame.margins), "source": source,
           "content": list(content_of(frame, tuple(source)) or ()) if source else None,
           "lines": len(found.get("elements") or []), "points": {}}
    for name, point in orange_patches(frame).items():
        if point is None:
            out["points"][name] = {"point": None}
            continue
        checked = text_at(found, frame, *point)
        out["points"][name] = {"point": [round(v, 1) for v in point], "result": checked.result, "text": checked.text}
    ruler = (frame.width - frame.margins[0] / 2, (frame.height - frame.margins[1]) / 2)
    checked = text_at(found, frame, *ruler)
    out["ruler"] = {"point": list(ruler), "result": checked.result, "note": checked.note}
    return out


def text_check_verdict(measured: dict) -> dict:
    if "error" in measured:
        return common.check(False, measured["error"])
    points = measured["points"]
    words = {name: (points.get(name) or {}).get("text") for name in WORDS}
    ok = all(words[name] and WORDS[name].lower() in words[name].lower() for name in WORDS)
    ruler = measured["ruler"]["result"] == "unchecked" and "ruler" in measured["ruler"]["note"]
    return common.check(ok and ruler and measured["margins"] != [0, 0],
                        f"text under the patches: {words} (want {WORDS}); on the ruler: {measured['ruler']['result']}; "
                        f"picture {measured['delivered']} with margins {measured['margins']}, capture "
                        f"{measured['source']}, window part {measured['content']}")


class StandIn:
    """A driver and page in this process, as a 2x screen delivers it: a capture of 800x600 px, delivered as the
    window's 400x300 plus the driver's rulers (64 right, 38 below). A blue square moves when animating; two
    orange patches carry words that the stand-in's text recognition reports in the capture's pixels."""

    CONTENT, CAPTURE = (400, 300), (800, 600)
    PATCHES = {"Juniper": (20, 120, 110, 150), "Quokka": (300, 255, 390, 285)}  # in the window's 400x300 px

    def __init__(self, title):
        self.title = title
        self.state = {"animate": False}
        self.t = 0
        self.sequence = 0

    def set(self, **values):
        self.state.update(values)

    def cover(self, on):
        return

    def _png(self):
        from io import BytesIO

        from PIL import Image

        if self.state["animate"]:
            self.t += 1
        from openskydive_bridge.window_frames import RULERS

        (width, height), (right, below) = self.CONTENT, RULERS
        image = Image.new("RGB", (width + right, height + below), (232, 232, 232))  # the rulers
        image.paste((244, 244, 244), (0, 0, width, height))
        for box in self.PATCHES.values():
            image.paste((255, 140, 26), box)
        image.paste((47, 107, 255), (20 + self.t * 7 % 300, 20, 80 + self.t * 7 % 300, 80))
        out = BytesIO()
        image.save(out, "PNG")
        return out.getvalue()

    def _check(self, code: str) -> str:
        """Run locate's check code as the driver would, against a capture of 800x600 with the two words."""
        import contextlib
        import io
        import struct

        header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", *self.CAPTURE)
        scale = self.CAPTURE[0] / self.CONTENT[0]
        elements = tuple(SimpleNamespace(label=word, rect=((x0 + 8) * scale, (y0 + 4) * scale, (x1 - x0 - 16) * scale,
                                                           (y1 - y0 - 8) * scale))
                         for word, (x0, y0, x1, y1) in self.PATCHES.items())
        observation = SimpleNamespace(screenshot=header, visual=SimpleNamespace(elements=elements, detail=""))
        computer = SimpleNamespace(app=lambda selector: SimpleNamespace(read=lambda **options: observation))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(code, {"computer": computer})  # noqa: S102 - the bridge's own check code, as the driver runs it
        return out.getvalue()

    async def call(self, name, arguments):
        await asyncio.sleep(0.01)
        if 'visual="always"' in arguments["code"]:
            return SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=self._check(arguments["code"]))])
        caption = ("Image 1.1\nImage: window 464x338 px\n"
                   "Window state (independent samples during capture): onScreen=true; ownerForeground=false.")
        return SimpleNamespace(isError=False, content=[
            SimpleNamespace(type="text", text=caption),
            SimpleNamespace(type="image", data=base64.b64encode(self._png()).decode())])

    async def read_resource(self, uri):
        await asyncio.sleep(1 / 30)
        if self.state["animate"]:
            self.sequence += 1
        from io import BytesIO

        from PIL import Image

        out = BytesIO()
        Image.new("RGB", (200, 150)).save(out, "JPEG")
        frame = {"sequence": self.sequence, "available": True, "image": base64.b64encode(out.getvalue()).decode()}
        return SimpleNamespace(contents=[SimpleNamespace(text=json.dumps(frame))])


if __name__ == "__main__":
    arguments = common.arguments(__doc__.splitlines()[0])
    common.write_result("window_read", arguments, asyncio.run(run(arguments)))
