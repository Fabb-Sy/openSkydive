"""PR #6's blue-square click benchmark, rerun on main's local model. TAKES YOUR MOUSE AND THE FRONT (~75 s a run).

The page (click_benchmark.html, unchanged from PR #6) measures everything itself; its result JSON is what counts.
It is shown in a full-window iframe of a small host page that only passes the page's result (its title, once the run
is over) back to this script. Nothing here reads the page's pixels or target except through the driver's picture.

Two modes, reported apart:

* ``--mode area``: main's product path, ``watch_click.WatchAndClick`` with ``region=`` (watch_area.AreaClicker), under
  the bridge's own ``Authorizer`` (act mode, confirmations off), ``TextFrames`` (one driver read with text recognition
  per look), the real ``MacForeground`` and ``desk_input``. As qa/local-model/click_bench.py's area scenarios do, this
  script answers the take-over question yes (after checking it as the overlay would) and answers the overlay's
  ``hands`` busy itself; no cloud planner, no app. Every stop the product makes is kept (``ended``, detail).
* ``--mode lower``: the thinnest loop on main's parts: the driver's plain picture read (no text recognition), main's
  backend ``locate`` on the canvas crop, the driver's click. No guards, no agreement, no checks: a floor for model and
  driver, not the product.

Usage (bridge venv with mlx-vlm and computer_use_agent; this checkout's bridge is put first on the path):
  <venv>/bin/python qa/live/click_bench/rerun.py --mode area --seed 1 --out <file.json>
  <venv>/bin/python qa/live/click_bench/rerun.py --mode lower --seed 1 --out <file.json>
  <venv>/bin/python qa/live/click_bench/rerun.py --self-check     # host page and region finder, no desktop
"""

import argparse
import asyncio
import json
import os
import platform
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "qa" / "local-model"))
sys.path.insert(0, str(ROOT / "bridge"))

import common  # noqa: E402  (qa/local-model/common.py: ChromeWindow, our_window, real_driver, percentiles)

INSTRUCTION = "click the blue square"  # PR #6's instruction, given to the model as is in both modes
SIZE, GRID, DURATION = 640, 16, 60
WINDOW = dict(position=(0, 0), size=(900, 880))  # canvas 640 pt; area under 60% of the window (main's MAX_AREA_SHARE)
LINE = (38, 43, 54)  # the canvas's grid lines (#262b36): how the canvas is found in the window's picture
TOL = 8

HOST = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>__TITLE__</title>
<style>html,body{margin:0;height:100%;background:#0b0d12;overflow:hidden}iframe{border:0;width:100%;height:100%;
display:block}</style></head><body><iframe id="f" src="__SRC__"></iframe><script>
var f=document.getElementById('f'),sent=false;
setInterval(function(){var d=f.contentDocument;if(!d)return;var t=d.title;
if(!sent&&t.charAt(0)==='{'){sent=true;fetch('/result',{method:'POST',body:t});}},200);
</script></body></html>"""


class Server:
    """click_bench/ plus the host page; keeps the page's result."""

    def __init__(self, query: dict):
        self.result = None
        owner = self
        src = "click_benchmark.html?" + urlencode(query)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _send(self, code, body=b"", kind="text/plain"):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                parts = urlsplit(self.path)
                if parts.path == "/host.html":
                    title = parse_qs(parts.query).get("title", ["click bench"])[0]
                    page = HOST.replace("__SRC__", src).replace("__TITLE__", title.replace("<", ""))
                    return self._send(200, page.encode(), "text/html; charset=utf-8")
                if parts.path == "/click_benchmark.html":
                    return self._send(200, (HERE / "click_benchmark.html").read_bytes(), "text/html; charset=utf-8")
                self._send(404)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if urlsplit(self.path).path == "/result":
                    owner.result = json.loads(body)
                self._send(204)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


def canvas_region(image, content) -> list[int] | None:
    """The canvas in the picture's px: the outermost rows and columns that are mostly its grid lines' colour."""
    import numpy as np

    width, height = content
    rgb = np.asarray(image.convert("RGB"), dtype=np.int16)[:height, :width]
    # The driver's picture is at window points: the 2x canvas's 2 px lines come out blended toward the background
    # (#262b36 over #0b0d12 reads about (26, 29, 37)), so any grey between the two counts.
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    near = (r >= 16) & (r <= LINE[0] + TOL) & (g >= 18) & (g <= LINE[1] + TOL) & (b >= 24) & (b <= LINE[2] + TOL)
    cols = np.nonzero(near.sum(axis=0) >= 0.5 * SIZE * width / 1000)[0]  # a grid line spans the canvas
    rows = np.nonzero(near.sum(axis=1) >= 0.5 * SIZE * width / 1000)[0]
    if len(cols) < GRID or len(rows) < GRID:
        return None
    side = int(cols[-1]) + 1 - int(cols[0])  # the canvas is square; its top from its bottom line (the title bar's
    return [int(cols[0]), int(rows[-1]) + 1 - side, int(cols[-1]) + 1, int(rows[-1]) + 1]  # edge is a long row too


async def wait_result(server: Server, timeout: float) -> dict | None:
    end = time.monotonic() + timeout
    while time.monotonic() < end and server.result is None:
        await asyncio.sleep(0.1)
    return server.result


def page_numbers(result: dict | None) -> dict:
    if not result:
        return {}
    keep = ("correct", "misses", "accuracy_pct", "clicks_per_min", "reaction_ms", "early_hits", "rejected_untrusted",
            "params")
    return {k: result.get(k) for k in keep}


async def area_run(call, app, region, backend, seconds: float, desk) -> dict:
    """watch_and_click(region=...) as qa/local-model/click_bench.py's area_scenario runs it, on this page."""
    from click_bench import Clicks, area_speed, outside_points, question_problem, unpictured
    from openskydive_bridge.arbiter import Arbiter
    from openskydive_bridge.authorizer import Authorizer
    from openskydive_bridge.confirmation import Confirmations
    from openskydive_bridge.gate import Gate
    from openskydive_bridge.run import Run
    from openskydive_bridge.scope import EveryApp
    from openskydive_bridge.watch_click import TextFrames, WatchAndClick, input_watch

    confirmations, asked, hands = Confirmations(), [], []

    def emit(event):
        if event.type == "confirm":
            problem = question_problem(event, picture=True)
            asked.append(unpictured(event.fields) | ({"problem": problem} if problem else {}))
            confirmations.answer(event.fields["id"], problem is None)
        elif event.type == "hands":
            hands.append(event.fields["state"])
            if event.fields["state"] == "busy":
                run.hands.ready(event.fields["agreement"], True)

    run = Run("t1", emit)
    arbiter = Arbiter(lambda: confirmations.waiting)
    arbiter.begin(run.say)
    authorizer = Authorizer(run, Gate("act", EveryApp(), confirm=False), confirmations, arbiter,
                            on_refused=lambda title, code: None, foreground=desk.foreground, pictures=True)
    clicks = Clicks(call)

    async def step(name, arguments):
        result = await clicks(name, arguments)
        text = " ".join(getattr(block, "text", "") or "" for block in getattr(result, "content", None) or [])
        authorizer.step_ended("tool_result", {"result": text})
        return result

    tool = WatchAndClick(TextFrames(clicks, authorizer), backend, step, authorizer, watch=input_watch(desk.idle),
                         holds=lambda: authorizer.holds, front=desk.foreground.front, revoke=authorizer.revoke,
                         desk=desk.desk, hands_busy=authorizer.hands_busy, hands_free=authorizer.hands_free)
    started = time.monotonic()
    done = await tool({"app": app, "target": INSTRUCTION, "region": region, "max_seconds": seconds,
                       "max_clicks": 1000})
    finished = time.monotonic()
    authorizer.ended(stopped=False)
    record = done.record
    cycles = record.get("cycles", [])
    return {"ended": done.ended, "text": done.text, "clicks": done.clicks, "click_calls": len(clicks.spans),
            "asked": asked, "hands": hands, "missed": authorizer._missed,  # noqa: SLF001
            "loop_seconds": round(finished - started, 3), "outside_area": outside_points(clicks.points, region),
            "first": record.get("first"),
            "parts": {name: common.percentiles([c[name] for c in cycles if name in c])
                      for name in ("frame_ms", "model_ms", "read_to_click_ms", "click_ms")},
            "late": sum(1 for c in cycles if "late_ms" in c),
            "misses_by_code": _count(c.get("miss") for c in cycles if "miss" in c),
            "speed": area_speed(cycles, clicks.spans, None, len(clicks.spans), finished - started),
            "cycles": cycles}


def _count(items) -> dict:
    found: dict = {}
    for item in items:
        found[item] = found.get(item, 0) + 1
    return found


async def lower_run(call, app, region, backend, seconds: float, read: str = "plain") -> dict:
    """Read, locate in the canvas crop, click; for ``seconds``. Nothing else. ``read``: the driver's plain picture
    read, or ``text``: the product's read with text recognition (point_check.check_code), lines not used."""
    from openskydive_bridge.pixels import decode
    from openskydive_bridge.point_check import check_code, new_mark
    from openskydive_bridge.watch_click import click_code
    from openskydive_bridge.window_frames import frame_from_result, image_code, window_of

    cycles = []
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        cycle = {}
        t0 = time.monotonic()
        code = image_code(app) if read == "plain" else check_code(app, new_mark())
        result = await call("computer_use", {"title": "Look", "code": code})
        t1 = time.monotonic()
        frame = frame_from_result(result, t0)
        if isinstance(frame, str):
            cycle["error"] = frame
            cycles.append(cycle)
            continue
        which = window_of(frame.caption)
        image = decode(frame.data)
        crop = image.crop(region)
        t2 = time.monotonic()
        point = await asyncio.to_thread(backend.locate, crop, INSTRUCTION)
        t3 = time.monotonic()
        x, y = round(point.x) + region[0], round(point.y) + region[1]
        code = click_code(app, x, y, which[0] if which else None)
        clicked = await call("computer_use", {"title": "Click", "code": code})
        t4 = time.monotonic()
        cycle.update(frame_ms=round((t1 - t0) * 1000, 1), decode_ms=round((t2 - t1) * 1000, 1),
                     model_ms=round((t3 - t2) * 1000, 1), click_ms=round((t4 - t3) * 1000, 1),
                     read_to_click_ms=round((t3 - t0) * 1000, 1), cycle_ms=round((t4 - t0) * 1000, 1),
                     confidence=round(point.confidence, 3), error=bool(getattr(clicked, "isError", False)) or None)
        cycles.append(cycle)
    return {"cycles_run": len(cycles), "errors": sum(1 for c in cycles if c.get("error")),
            "parts": {name: common.percentiles([c[name] for c in cycles if name in c])
                      for name in ("frame_ms", "decode_ms", "model_ms", "click_ms", "read_to_click_ms", "cycle_ms")},
            "cycles": cycles}


class Desk:
    def __init__(self):
        from openskydive_bridge.desk_input import desk_input
        from openskydive_bridge.foreground import MacForeground
        from openskydive_bridge.hands_off import desktop_idle

        self.foreground = MacForeground()
        self.idle = desktop_idle()
        self.desk = desk_input()


async def real(args) -> dict:
    from openskydive_bridge.locate_model import Unavailable, choose
    from openskydive_bridge.pixels import decode
    from openskydive_bridge.watch_click import TextFrames

    backend = choose(os.environ)
    if isinstance(backend, Unavailable):
        return {"not_ready": backend.reason}
    t = time.monotonic()
    backend.load()
    load_ms = round((time.monotonic() - t) * 1000)
    from PIL import Image

    warm = []
    for _ in range(2):  # first calls compile kernels: off the clock, as PR #6's run did
        t = time.monotonic()
        backend.locate(Image.new("RGB", (SIZE, SIZE), (11, 13, 18)), INSTRUCTION)
        warm.append(round((time.monotonic() - t) * 1000))
    query = {"grid": GRID, "size": SIZE, "duration": DURATION, "seed": args.seed,
             "label": f"main {args.mode} s{args.seed}"}
    server = Server(query)
    title = f"OSD click rerun {args.mode} {secrets.token_hex(3)}"
    connection = await common.real_driver()
    window = None
    try:
        call = connection.call
        await common.none_titled(call, title)
        window = common.ChromeWindow(server.url + "host.html", title, **WINDOW)
        await asyncio.sleep(4)
        app = await common.our_window(call, title)

        async def yes(*a, **k):
            return None

        looked = await TextFrames(call, yes)(app)  # one read before the loop: where the canvas is in the picture
        if isinstance(looked, str):
            return {"error": looked}
        frame = looked[0]
        image = decode(frame.data)
        image.save(args.out.with_suffix(".first.png"))  # the bench's own window, before the loop
        region = canvas_region(image, (frame.width - frame.margins[0], frame.height - frame.margins[1]))
        meta = {"picture": [frame.width, frame.height], "margins": list(frame.margins), "region": region,
                "caption": frame.caption[:300], "model_load_ms": load_ms, "warmup_ms": warm,
                "backend": type(backend).__name__}
        if region is None:
            return {**meta, "error": "the canvas was not found in the picture"}
        seconds = DURATION + 5  # the page starts on the first hit and ends itself at 60 s
        if args.mode == "area":
            out = await area_run(call, app, region, backend, seconds, Desk())
        else:
            out = await lower_run(call, app, region, backend, seconds, args.read)
        page = await wait_result(server, 8)
        return {**meta, "page": page_numbers(page), "page_raw": page, "loop": out}
    finally:
        if window:
            window.close()
        await connection.close()
        server.close()


def self_check() -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (900, 880), (11, 13, 18))
    draw = ImageDraw.Draw(image)
    for i in range(17):
        p = 130 + i * 40
        draw.line((130 + 0, p, 130 + 640, p), fill=LINE)
        draw.line((p, 130, p, 130 + 640), fill=LINE)
    found = canvas_region(image, (900, 880))
    assert found is not None and abs(found[0] - 130) <= 2 and abs(found[2] - 771) <= 3, found
    server = Server({"grid": 16, "seed": 1})
    import urllib.request

    host = urllib.request.urlopen(server.url + "host.html?title=t%201").read().decode()
    assert "<title>t 1</title>" in host and "click_benchmark.html?grid=16&seed=1" in host
    assert b"BEGIN-LOGIC" in urllib.request.urlopen(server.url + "click_benchmark.html").read()
    urllib.request.urlopen(urllib.request.Request(server.url + "result", data=b'{"correct": 3}', method="POST"))
    assert server.result == {"correct": 3}
    server.close()
    print("self-check ok", found)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("area", "lower"))
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--read", choices=("plain", "text"), default="plain", help="lower mode's picture read")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.self_check:
        return self_check()
    if not args.mode or not args.out:
        parser.error("--mode and --out are needed for a real run")
    result = asyncio.run(real(args))
    result = {"mode": args.mode, "seed": args.seed, "read": args.read, "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "source": common.git_state(), "driver": common.driver_version(),
              "machine": {"system": sys.platform, "machine": platform.machine()}, **result}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False))
    page = result.get("page") or {}
    print(json.dumps({"mode": args.mode, "seed": args.seed, "page": {k: page.get(k) for k in
                      ("correct", "misses", "accuracy_pct", "clicks_per_min", "reaction_ms")},
                      "ended": (result.get("loop") or {}).get("ended"), "error": result.get("error")}))


if __name__ == "__main__":
    main()
