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
    expected = [
        "4af33f6ad04c4c0b2e73000c07feb442ed3b7845258f8536f0f174dead9d21cd",
        "dd0f010b13761b5ba8d99e8d8279819980f371afcf3a97783edbf9105f2d7e8e",
        "85d4228fc06ab14d89e681f426541d172dc018e1e47b23304f5089ad01b98005",
        "20bc82392fd87792175cf7590943be5487c71934bb899d8f506831a961cfd843",
        "34c87ed6639a1ef9c3c5ff999f255900be556f3915f5f7e45aa4b2f8467083a2",
        "f18956c7be97e1c11d91f83bb42b285954339a2dd9a7ea44c1f8a8ea22998308",
    ]
    got = [json.loads(row)["fingerprint"] for row in (runner.FOLDER/"calc.jsonl").read_text().splitlines()]
    print("Matching ARM64 requests", [x == y for x, y in zip(expected, got, strict=True)])
    assert got == expected
    temporary.cleanup()
