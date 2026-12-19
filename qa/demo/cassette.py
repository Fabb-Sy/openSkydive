"""One synthetic demo per cassette. The replay handler has no upstream."""
import base64
import hashlib
import io
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from PIL import Image
from openskydive_bridge.redact import Redactor

RERECORD = "大模型看到的内容变了，需要用真模型重录"


BROWSER = "application:<demo-browser>"
APP_ID = re.compile(r"application:[a-f0-9]{32}\b")


WINDOW = re.compile(
    r'^Window 0(?:: "(?:[^"\\]|\\.)*")?, App: "Google Chrome for Testing"(?: \(window scope\))?; '
    r"computer\.app\('(application:[0-9a-f]{32})'\)\.read\(window=0\)\.$", re.M)
SELECTOR = re.compile(r"""computer\.app\((['"])(application:[a-f0-9]{32})\1\)""")


def browser_id(req):
    """Only the driver window header binds an ephemeral selector to Chrome."""
    ids = set()
    for msg in req["messages"]:
        if msg["role"] == "tool":
            content = msg["content"]
            for part in content if isinstance(content, list) else [content]:
                text = part if isinstance(part, str) else part.get("text", "")
                ids.update(WINDOW.findall(text))
    if len(ids) != 1:
        raise ValueError("expected one Chrome application selector")
    return ids.pop()


def portable_args(req, fn):
    args = fn.get("arguments", "")
    if fn.get("name") != "computer_use" or not isinstance(args, str) or not APP_ID.search(args):
        return args
    code = json.loads(args)["code"]
    ids = [match[1] for match in SELECTOR.findall(code)]
    if not ids:
        return args
    if set(ids) != {browser_id(req)} or args.count(ids[0]) != len(ids):
        raise ValueError("ambiguous application selector")
    return args.replace(ids[0], BROWSER)


def normalize(value, driver=False):
    if isinstance(value, list):
        return [normalize(v, driver) for v in value]
    if isinstance(value, dict):
        if value.get("type") == "image_url":
            image = value["image_url"]
            url = image["url"] if isinstance(image, dict) else image
            if not url.startswith("data:image/"):
                raise ValueError("expected an inline screenshot")
            with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1], validate=True))) as im:
                return {"pixels": im.size}
        return {k: normalize(v, driver) for k, v in value.items()}
    if isinstance(value, str):
        if driver:
            value = re.sub(r"(?<=computer\.app\('application:)[0-9a-f]{32}(?='\))", "<id>", value)
        value = re.sub(r"/tmp/qa-demo-[\w-]+/", "/tmp/qa-demo-*/", value)
        return re.sub(r"\b\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z\b", "<utc>", value)
    return value


def fingerprint(req):
    messages = []
    for msg in req["messages"]:
        entry = {k: v for k, v in msg.items() if k not in ("id", "timestamp", "tool_call_id")}
        if entry.get("tool_calls"):
            entry["tool_calls"] = [{k: v for k, v in call.items() if k != "id"} for call in entry["tool_calls"]]
            for call in entry["tool_calls"]:
                fn = call.get("function", {})
                args = fn.get("arguments", "")
                if isinstance(args, str) and APP_ID.search(args):
                    call["function"] = {**fn, "arguments": portable_args(req, fn)}
        # Jiuwen also puts the driver's image caption next to its screenshot in a user message.
        content = msg.get("content")
        picture = isinstance(content, list) and any(
            isinstance(part, dict) and part.get("type") == "image_url" for part in content)
        messages.append(normalize(entry, msg["role"] == "tool" or picture))
    data = {k: req.get(k) for k in ("model", "system", "tools", "tool_choice", "stream")}
    data["messages"] = messages
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def clean_reply(reply, sse, turn=0, req=None):
    """Retain model output, remove service identifiers and opaque signatures."""
    def clean(data):
        obj = json.loads(data)
        obj["id"] = "demo"
        obj["created"] = 0
        for key in ("system_fingerprint", "service_tier", "usage"):
            obj.pop(key, None)
        for choice in obj.get("choices", []):
            message = choice.get("message") or choice.get("delta") or {}
            if "reasoning_details" in message:
                details = [{k: v for k, v in d.items() if k != "signature"}
                           for d in message.pop("reasoning_details") or [] if "text" in d]
                if details:
                    message["reasoning_details"] = details
            for i, call in enumerate(message.get("tool_calls") or []):
                if req and not sse and "function" in call:
                    fn = call["function"]
                    fn["arguments"] = portable_args(req, fn)
                if call.get("id"):
                    call["id"] = f"call_{turn}_{call.get('index', i)}"
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    if not sse:
        return clean(reply)
    return "".join("data: " + (data if data == "[DONE]" else clean(data)) + "\n\n"
                   for line in reply.splitlines() if line.startswith("data:") and (data := line[5:].strip()))


class Tape:
    def __init__(self, path: Path, *, record=False):
        self.path = path
        self.lock = threading.Lock()
        self.error = None
        self.index = 0
        self.rows = [] if record else [json.loads(line) for line in path.read_text().splitlines()]
        self.record = record

    def capture(self, req, body, ctype):
        with self.lock:
            if not self.record:
                raise RuntimeError("read-only cassette")
            reply = body.decode()
            if (Redactor.from_env(os.environ).scrub(reply) != reply
                    or re.search(r"data:image/|/(?:Users|home)/|Bearer ", reply, re.I)):
                self.error = "unsafe response, cassette discarded"
                return
            sse = "event-stream" in ctype
            self.rows.append(dict(fingerprint=fingerprint(req), sse=sse, reply=clean_reply(reply, sse, len(self.rows), req)))

    def finish(self):
        with self.lock:
            if self.error:
                raise ValueError(self.error)
            if not self.rows or (not self.record and self.index != len(self.rows)):
                raise ValueError(f"{RERECORD} (consumed {self.index}/{len(self.rows)})")
            if self.record:
                self.path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows))

    def next(self, req):
        with self.lock:
            try:
                row = self.rows[self.index]
                if not self.error and row["fingerprint"] == fingerprint(req):
                    if BROWSER in row["reply"]:
                        row = {**row, "reply": row["reply"].replace(BROWSER, browser_id(req))}
                    self.index += 1
                    return row
            except (IndexError, KeyError, TypeError, ValueError, OSError):
                pass
            self.error = f"{RERECORD} ({self.path.stem}, request {self.index + 1})"


def replay_handler(tape, *, delay=0):
    class Replay(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            except (TypeError, ValueError):
                req = {}
            row = tape.next(req)
            if row:
                if delay:
                    time.sleep(delay)
                body = row["reply"].encode()
                stream = row["sse"]
            else:
                body = json.dumps({"error": {"message": tape.error}}).encode()
                stream = False
            self.send_response(200 if row else 400)
            self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            for chunk in body.splitlines(keepends=True) if stream else [body]:
                self.wfile.write(chunk)
                self.wfile.flush()

    return Replay
