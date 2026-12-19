"""Temporary, unpaid bootstrap. Bind handwritten replies to actual requests, then replay."""
import json
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler
import tempfile

from openskydive_bridge.model_config import DEFAULT_MODEL
import run_cassettes as runner
import model_proxy

if sys.platform != "linux" or not os.getenv("DISPLAY"):
    raise SystemExit("Use an isolated Linux Xvfb")

calls = [
    ("List applications", "computer.list_apps()"),
    ("Read Calculator", "app = computer.app('gnome-calculator'); app.read(view='tree')"),
    ("Clear Calculator", "app.press_key('escape')"),
    ("Enter the multiplication", "app.type_text('12*7')"),
    ("Evaluate", "app.press_key('return')"),
]


class Script(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert not req.get("stream")
        message = dict(role="assistant", content="Done.")
        if calls:
            title, code = calls.pop(0)
            args = json.dumps(dict(title=title, code=code))
            message.update(content=None, tool_calls=[dict(id=f"call_{len(calls)}", type="function",
                                                           function=dict(name="computer_use", arguments=args))])
        choice = dict(index=0, message=message, finish_reason="tool_calls" if message["content"] is None else "stop")
        body = json.dumps(dict(id="calc", object="chat.completion", created=0, model=DEFAULT_MODEL,
                               provider="Anthropic", choices=[choice],
                               usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2))).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


with model_proxy.S(("127.0.0.1", 0), Script) as server:
    model_proxy.TEST_UPSTREAM = f"127.0.0.1:{server.server_port}"
    os.environ[runner.run_demo.KEY_VARIABLE] = secrets.token_hex(16)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        temporary = tempfile.TemporaryDirectory()
        runner.FOLDER = runner.Path(temporary.name)
        sys.argv = [__file__, "--item", "calc", "--record-cassettes"]
        runner.main(bootstrap=True)
        assert not calls
    finally:
        server.shutdown()
    sys.argv = [__file__, "--item", "calc"]
    runner.main()
    temporary.cleanup()
