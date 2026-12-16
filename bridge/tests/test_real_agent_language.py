"""The instructions the real agent sends its model, read off the wire from a stand-in model server."""

import json
import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openskydive_bridge.real_agent import RealAgent

CHINESE = re.compile(r"[一-鿿]")
ANSWER = {
    "id": "stand-in",
    "object": "chat.completion",
    "created": 0,
    "model": "stand-in",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "Done."}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}


class _StandInModel(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def log_message(self, *args: object) -> None:
        return

    def do_POST(self) -> None:
        self.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        body = json.dumps(ANSWER).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def model_server() -> Iterator[tuple[str, list[dict]]]:
    _StandInModel.requests = []
    server = HTTPServer(("127.0.0.1", 0), _StandInModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", _StandInModel.requests
    server.shutdown()


async def _allow(title: str, code: str) -> bool:
    return True


async def test_the_model_is_instructed_without_chinese(model_server):
    pytest.importorskip("computer_use_agent")
    api_base, requests = model_server
    agent = RealAgent({"OPENSKYDIVE_PROVIDER": "custom", "OPENSKYDIVE_API_BASE": api_base, "OPENSKYDIVE_MODEL": "m"})
    try:
        await agent.run("Where is the Chrome icon?", "c", lambda kind, data: None, _allow)
    finally:
        await agent.close()

    system = "\n".join(m["content"] for m in requests[0]["messages"] if m["role"] == "system")
    assert system
    assert CHINESE.findall(system) == []
