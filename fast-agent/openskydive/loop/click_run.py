"""``openskydive run click``: a model-decided run on the click benchmark page.

1. Load the engine and warm it up (before anything is on screen).
2. Serve the benchmark folder plus a host page that shows the unmodified benchmark page in a
   full-window iframe. The host reports only *where* the canvas is (its screen rectangle) and,
   once the run is over, the page's own result JSON from the page title. It never reads pixels
   or the target.
3. Open the host in a separate Chrome ``--app`` window with a throw-away profile.
4. Capture the canvas rectangle, guard the window, and run the loop: engine decisions from frames,
   clicks through the executor. The page starts on the first correct click, so the model starts it.
5. Save the page's result with ``bench record`` and the loop's telemetry next to it.
"""

from __future__ import annotations

import functools
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HOST_PAGE = "_run_host.html"

# Shows the benchmark page unmodified in an iframe. Reports the canvas rectangle in screen points
# (layout only) every 250 ms and the page's result JSON when the page puts it in its title.
HOST_HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>openskydive run host</title>
<style>html,body{margin:0;height:100%;background:#0b0d12;overflow:hidden}
iframe{border:0;width:100%;height:100%;display:block}</style></head>
<body><iframe id="f" src="__SRC__"></iframe>
<script>
var f = document.getElementById('f'), sent = false;
function post(path, obj) {
  return fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(obj)});
}
setInterval(function () {
  var d = f.contentDocument;
  if (!d) return;
  var c = d.getElementById('grid');
  if (!c) return;
  var r = c.getBoundingClientRect(), fr = f.getBoundingClientRect();
  var ox = window.screenX + (window.outerWidth - window.innerWidth) / 2;
  var oy = window.screenY + (window.outerHeight - window.innerHeight);
  post('/rect', {x: ox + fr.left + r.left, y: oy + fr.top + r.top, w: r.width, h: r.height,
                 dpr: window.devicePixelRatio, focus: document.hasFocus(), visible: document.visibilityState});
  var t = d.title;
  if (!sent && t.charAt(0) === '{') { sent = true; post('/result', {title: t}); }
}, 250);
</script></body></html>
"""


class _Handler(SimpleHTTPRequestHandler):
    rects: "queue.Queue[dict]"
    results: "queue.Queue[str]"
    src: str

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.split("?")[0] == "/" + HOST_PAGE:
            body = HOST_HTML.replace("__SRC__", self.src).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/rect":
            self.rects.put(json.loads(body))
        elif self.path == "/result":
            self.results.put(json.loads(body)["title"])
        self.send_response(204)
        self.end_headers()


def serve(click_dir: Path, query: dict[str, str]):
    rects: queue.Queue = queue.Queue()
    results: queue.Queue = queue.Queue()
    src = "click_benchmark.html" + ("?" + urlencode(query) if query else "")
    handler = type("H", (_Handler,), {"rects": rects, "results": results, "src": src})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=str(click_dir)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, rects, results


def open_chrome(url: str, size_pt: int, profile: Path, pos=(80, 60)) -> subprocess.Popen:
    shutil.rmtree(profile, ignore_errors=True)
    (profile / "Default").mkdir(parents=True)
    # Translation off: Chrome otherwise offers to translate on a non-English system and the bubble
    # lands on the canvas.
    (profile / "Default" / "Preferences").write_text(json.dumps(
        {"translate": {"enabled": False}, "intl": {"accept_languages": "en-US,en"}}))
    w, h = size_pt + 120, size_pt + 280
    return subprocess.Popen(
        [CHROME, f"--user-data-dir={profile}", f"--app={url}", f"--window-position={pos[0]},{pos[1]}",
         f"--window-size={w},{h}", "--no-first-run", "--no-default-browser-check",
         "--disable-features=Translate,TranslateUI", "--lang=en-US", "--accept-lang=en-US"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_stable_rect(rects: queue.Queue, timeout: float = 20.0, n: int = 4) -> dict:
    """The canvas rectangle once it has been reported ``n`` times in a row unchanged."""
    deadline = time.monotonic() + timeout
    last, same = None, 0
    while time.monotonic() < deadline:
        try:
            r = rects.get(timeout=max(0.01, deadline - time.monotonic()))
        except queue.Empty:
            break
        key = tuple(round(r[k], 1) for k in ("x", "y", "w", "h"))
        same = same + 1 if key == last else 1
        last = key
        if same >= n and r["w"] > 0:
            return r
    raise RuntimeError("the benchmark page did not report a stable canvas position")


def _activate(pid: int) -> None:
    subprocess.run(["osascript", "-e",
                    f'tell application "System Events" to set frontmost of (first process whose unix id is {pid}) to true'],
                   capture_output=True, timeout=5)


class _FrameSaver:
    """Passes calls through to the engine and keeps the first ``n`` frames it saw, as evidence."""

    def __init__(self, engine, n: int):
        self.engine, self.n, self.kept = engine, n, []
        self.name = engine.name

    def locate(self, pixels, instruction):
        pt = self.engine.locate(pixels, instruction)
        if len(self.kept) < self.n:
            self.kept.append((pixels, pt))
        return pt

    def write(self, d: Path) -> None:
        if not self.kept:
            return
        from PIL import Image, ImageDraw

        d.mkdir(exist_ok=True)
        for i, (px, pt) in enumerate(self.kept):
            im = Image.fromarray(px[..., 2::-1].copy()).resize((px.shape[1] // 2, px.shape[0] // 2))
            x, y = pt.x / 2, pt.y / 2
            ImageDraw.Draw(im).ellipse((x - 6, y - 6, x + 6, y + 6), outline=(255, 60, 60), width=2)
            im.save(d / f"{i:03d}.png")


def run_click(args, engine, log=print) -> int:
    from openskydive.cli import CLICK_DIR, click_query, result_filename, validate_click_result
    from openskydive.executor import Executor, Rules
    from openskydive.executor.watch import MOUSE_DOWN_UP, InputWatch
    from openskydive.streams import ChangeGate, ScreenStream, now_ns
    from openskydive.telemetry import format_summary, summarize

    from .core import ClickLoop, cycle_records, write_jsonl
    from .guard import GuardedDriver, GuardWatch, WindowGuard

    if getattr(engine, "test_only", False) and not args.dry_run:
        log("refusing: test-only engines cannot make a recorded benchmark run (only --dry-run)")
        return 2
    import numpy as np

    side = 2 * (args.size or 640)  # the canvas at 2x, as it will be captured on a Retina display
    for i in range(2):  # the first call compiles kernels (seconds); keep it off the clock
        t = time.perf_counter()
        engine.locate(np.zeros((side, side, 4), np.uint8), args.instruction)
        log(f"warm-up {i}: {(time.perf_counter() - t) * 1e3:.0f} ms")
    out_dir = Path(args.out) if args.out else CLICK_DIR / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    query = click_query(args)
    httpd, rects, results = serve(CLICK_DIR, query)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/{HOST_PAGE}"
    profile = Path(tempfile.gettempdir()) / "openskydive-run-chrome"
    chrome = open_chrome(url, args.size or 640, profile)
    stream = watch = gwatch = drv = None
    stops: list[tuple[str, str]] = []
    try:
        rect = wait_stable_rect(rects)
        region = (rect["x"], rect["y"], rect["w"], rect["h"])
        log(f"canvas at {region} pt, dpr {rect['dpr']}, chrome pid {chrome.pid}")
        _activate(chrome.pid)
        time.sleep(0.5)
        guard = WindowGuard(chrome.pid, region)
        bad = guard.check()
        if bad is not None:
            log(f"refusing to start: {bad}")
            return 3
        duration = args.duration or 60
        rules = Rules(region=region, time_limit_s=duration + args.start_timeout, max_rate_hz=args.max_rate,
                      min_confidence=args.min_confidence)
        stream = ScreenStream(region=region).start()
        log(f"capturing {stream.width}x{stream.height} px, scale {stream.scale}")

        if args.dry_run:
            from openskydive.cli import _DryRunDriver
            base = _DryRunDriver(0.095)
        else:
            from openskydive.executor.driver import CuaDriver
            base = CuaDriver()
        executor = None

        def violation(detail):
            stops.append(("window_guard", detail))
            if executor is not None:
                executor.stop("window_guard", detail)

        drv = GuardedDriver(base, guard, on_violation=violation)
        tel = out_dir / f".run-{os.getpid()}.executor.jsonl"
        executor = Executor(drv, rules, telemetry_path=tel)
        mousedowns: list[int] = []

        def on_user(ev):
            executor.stop("user_input", f"{ev.name} pid={ev.pid} at ({ev.x:.0f}, {ev.y:.0f})", trigger_ns=ev.rx)

        def on_own(ev):
            if ev.type in MOUSE_DOWN_UP and not rules.contains(ev.x, ev.y):
                executor.stop("pointer_outside_region", f"own {ev.name} at ({ev.x:.0f}, {ev.y:.0f})", trigger_ns=ev.rx)
            if ev.type == 1:
                mousedowns.append(ev.rx)

        watch = InputWatch(on_user, on_own).start()
        gwatch = GuardWatch(guard, violation).start()
        gate = ChangeGate(threshold=args.gate_threshold, step=args.gate_step)
        seen = _FrameSaver(engine, args.save_frames)
        executor.start()
        from .crop import CropPolicy
        crop = None if args.crop == "full" else CropPolicy(args.crop, margin=args.crop_margin, min_side=args.crop_min_side,
                                                            min_confidence=args.crop_min_confidence)
        loop = ClickLoop(stream, seen, executor, args.instruction, gate=gate, crop=crop, settle_s=args.settle_ms / 1000,
                         retry_s=args.retry_ms / 1000, log=log if args.verbose else None).start()
        t0 = now_ns()
        log(f"running: engine {engine.name}, instruction {args.instruction!r}, rules {rules}")
        result_text = None
        while executor.running and not loop.stopped:
            try:
                result_text = results.get(timeout=0.05)
                break
            except queue.Empty:
                pass
        executor.stop("page_finished" if result_text else "stopped")
        report = executor.wait(5)
        loop.stop()
        loop.join(10)
        if result_text is None:  # the page may finish just as the executor stops
            try:
                result_text = results.get(timeout=1.5)
            except queue.Empty:
                pass
        elapsed = (now_ns() - t0) / 1e9

        # ---- save -----------------------------------------------------------------------
        recs = cycle_records(loop.report.cycles, executor.sent, mousedowns)
        res = json.loads(result_text) if result_text else None
        stem = result_filename(res)[:-5] if res and not validate_click_result(res) else \
            time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "_" + (args.label or "unfinished")
        res_path = None
        if res is not None and not validate_click_result(res):
            if args.dry_run:
                log("dry run: page result not recorded")
            else:
                res_path = out_dir / f"{stem}.json"
                res_path.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
        tel_path = out_dir / f"{stem}.telemetry.jsonl"
        write_jsonl(tel_path, recs)
        write_jsonl(out_dir / f"{stem}.frames.jsonl", loop.frames)
        meta = {
            "engine": engine.name, "engine_options": getattr(engine, "options", None), "instruction": args.instruction,
            "page_query": query, "region_pt": list(region), "capture_px": [stream.width, stream.height],
            "scale": list(stream.scale), "rules": rules.__dict__ | {"region": list(region)},
            "gate": {"threshold": gate.threshold, "step": gate.step}, "settle_ms": args.settle_ms,
            "retry_ms": args.retry_ms, "crop": {"mode": args.crop, "min_side": args.crop_min_side,
                                                "margin": args.crop_margin, "min_confidence": args.crop_min_confidence},
            "dry_run": args.dry_run, "elapsed_s": elapsed,
            "stop": report.to_dict() if report else None, "guard_violations": stops,
            "guard_checks": guard.checks, "guard_refused_clicks": drv.refused,
            "loop": {"frames_read": loop.report.frames_read, "frames_changed": loop.report.frames_changed,
                     "frames_unread": loop.report.frames_unread, "cycles": len(loop.report.cycles),
                     "error": repr(loop.error) if loop.error else None},
            "mousedowns": len(mousedowns), "clicks_sent": executor.clicks_sent,
            "page_result": str(res_path) if res_path else None,
        }
        (out_dir / f"{stem}.run.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        tel.unlink(missing_ok=True)
        seen.write(out_dir / f"{stem}.frames")
        log(json.dumps({k: meta[k] for k in ("stop", "loop", "clicks_sent", "guard_violations")}, default=str))
        if res:
            log("page: " + json.dumps({k: res.get(k) for k in ("correct", "misses", "accuracy_pct", "clicks_per_min", "reaction_ms")}))
        with open(tel_path, encoding="utf-8") as f:
            log(format_summary(summarize(f)))
        log(f"saved {res_path or '(no page result)'}, {tel_path}")
        return 0 if res_path or args.dry_run else 1
    finally:
        for c in (gwatch, watch, stream):
            if c is not None:
                c.close()
        if drv is not None and hasattr(drv.driver, "close"):
            drv.driver.close()
        chrome.terminate()
        try:
            chrome.wait(10)
        except subprocess.TimeoutExpired:
            chrome.kill()
        httpd.shutdown()
