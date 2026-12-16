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
        try:  # what is opened so far is closed if setting up fails (our_chrome raises when it cannot tell)
            call = connection.call
            read_resource = connection.session.read_resource
            before = await common.chrome_instances(call)
            server = common.PageServer({"animate": False})
            cleanup.append(server.close)
            window = common.ChromeWindow(server.url + "animate.html", title)
            cleanup.append(window.close)
            time.sleep(3)  # let the window open and draw
            app = await common.our_chrome(call, before)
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
                                                f"{measured['preview']['still']['fps']} while still"),
    }
    return {"measured": measured, "checks": checks}


class StandIn:
    """A driver and page in this process: a window of 400x300 with a blue square that moves when animating."""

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
        image = Image.new("RGB", (400, 300), (244, 244, 244))
        image.paste((47, 107, 255), (20 + self.t * 7 % 300, 20, 80 + self.t * 7 % 300, 80))
        out = BytesIO()
        image.save(out, "PNG")
        return out.getvalue()

    async def call(self, name, arguments):
        await asyncio.sleep(0.01)
        caption = ("Image 1.1\nImage: window 400x300 px\n"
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
