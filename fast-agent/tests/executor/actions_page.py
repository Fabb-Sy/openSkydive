"""The live actions page: a local server plus a separate Chrome ``--app`` window.

The page (``actions_page.html``) posts every DOM event it sees, with ``isTrusted``, to
``/log``; :class:`Page` keeps them so a live test verifies an action by the page's own record.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HERE = Path(__file__).resolve().parent


class Page:
    def __init__(self, x: int = 80, y: int = 80, w: int = 720, h: int = 520):
        self.events: list[dict] = []
        self.geometry: dict | None = None
        lock = self._lock = threading.Lock()
        page = self

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *a, **kw):
                super().__init__(*a, directory=str(HERE), **kw)

            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                for e in json.loads(body or b"[]"):
                    with lock:
                        if e.get("type") == "geometry":
                            page.geometry = e
                        else:
                            page.events.append(e)
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.profile = tempfile.mkdtemp(prefix="skydive-actions-")
        url = f"http://127.0.0.1:{self.server.server_port}/actions_page.html"
        self.chrome = subprocess.Popen(
            [CHROME, f"--user-data-dir={self.profile}", f"--app={url}", f"--window-position={x},{y}",
             f"--window-size={w},{h}", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.pid = self.chrome.pid
        deadline = time.time() + 20
        while self.geometry is None and time.time() < deadline:
            time.sleep(0.1)
        if self.geometry is None:
            self.close()
            raise RuntimeError("actions page did not load")
        self.region = (float(x), float(y), float(w), float(h))

    def point(self, name: str, fx: float = 0.5, fy: float = 0.5) -> tuple[float, float]:
        """Global screen point at fraction (fx, fy) of a page element's rect."""
        g = self.geometry
        left, top, width, height = g[name]
        return (g["screenX"] + left + fx * width, g["screenY"] + g["chromeY"] + top + fy * height)

    def mark(self) -> int:
        with self._lock:
            return len(self.events)

    def since(self, mark: int, wait: float = 0.5) -> list[dict]:
        time.sleep(wait)  # the page flushes every 50 ms
        with self._lock:
            return [e for e in self.events[mark:] if e.get("trusted")]

    def close(self) -> None:
        self.chrome.terminate()
        try:
            self.chrome.wait(5)
        except subprocess.TimeoutExpired:
            self.chrome.kill()
        self.server.shutdown()
