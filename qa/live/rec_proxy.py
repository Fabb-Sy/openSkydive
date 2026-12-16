"""Recording reverse proxy to https://api.anthropic.com for timing model calls.

python rec_proxy.py PORT LOGFILE
Forwards every request unchanged (headers incl. auth pass through, never logged) and streams the
response back as it arrives. Logs one JSON line per call: start/first-byte/end (unix s), path,
model, stream flag, request size, status, usage, and per content type the text length
(thinking vs visible). Request bodies (screen trees, screenshots) are not stored.
"""
import http.client, http.server, json, socketserver, ssl, sys, threading, time

UP = "api.anthropic.com"
PORT, LOG = int(sys.argv[1]), sys.argv[2]
lock = threading.Lock()


def summarize(body: bytes, ctype: str):
    out = {}
    try:
        if "event-stream" in ctype:
            text = body.decode("utf-8", "replace")
            kinds, usage, oai = {}, {}, {}
            for line in text.splitlines():
                if not line.startswith("data:"): continue
                d = line[5:].strip()
                if d == "[DONE]": continue
                try: e = json.loads(d)
                except ValueError: continue
                t = e.get("type")
                if t == "message_start":
                    usage.update(e["message"].get("usage") or {})
                    if "input_transformations" in e["message"]:  # thinking blocks the API dropped or let through
                        out["input_transformations"] = e["message"]["input_transformations"]
                elif t == "message_delta": usage.update(e.get("usage") or {})
                elif t == "content_block_delta":
                    dl = e["delta"]; k = dl.get("type")
                    n = len(dl.get("thinking") or dl.get("text") or dl.get("partial_json") or "")
                    kinds[k] = kinds.get(k, 0) + n
                elif "choices" in e:  # OpenAI-compatible stream
                    for ch in e["choices"]:
                        dl = ch.get("delta") or {}
                        for k in ("content", "reasoning_content", "reasoning"):
                            if dl.get(k): kinds[k] = kinds.get(k, 0) + len(dl[k])
                        for tc in dl.get("tool_calls") or []:
                            a = (tc.get("function") or {}).get("arguments") or ""
                            kinds["tool_args"] = kinds.get("tool_args", 0) + len(a)
                    if e.get("usage"): oai = e["usage"]
            out["chars"] = kinds; out["usage"] = usage or oai
        else:
            e = json.loads(body)
            out["usage"] = e.get("usage")
            if "input_transformations" in e:
                out["input_transformations"] = e["input_transformations"]
            kinds = {}
            for b in e.get("content") or []:
                k = b.get("type")
                n = len(json.dumps(b.get("input"), ensure_ascii=False)) if k == "tool_use" else len(b.get("thinking") or b.get("text") or "")
                kinds[k] = kinds.get(k, 0) + n
            for ch in e.get("choices") or []:
                m = ch.get("message") or {}
                for k in ("content", "reasoning_content", "reasoning"):
                    if m.get(k): kinds[k] = kinds.get(k, 0) + len(m[k])
                for tc in m.get("tool_calls") or []:
                    kinds["tool_args"] = kinds.get("tool_args", 0) + len((tc.get("function") or {}).get("arguments") or "")
            out["chars"] = kinds
    except Exception as ex:  # keep the proxy alive
        out["parse_error"] = repr(ex)[:200]
    return out


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def do_POST(self):
        t0 = time.time()
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        try: req = json.loads(body)
        except ValueError: req = {}
        hdrs = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "accept-encoding", "connection", "content-length")}
        hdrs["Host"] = UP; hdrs["Accept-Encoding"] = "identity"; hdrs["Content-Length"] = str(len(body))
        c = http.client.HTTPSConnection(UP, context=ssl.create_default_context(), timeout=300)
        c.request("POST", self.path, body, hdrs)
        r = c.getresponse()
        t1 = time.time()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "connection", "content-length", "content-encoding"):
                self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked"); self.send_header("Connection", "close")
        self.end_headers()
        buf = bytearray()
        while True:
            chunk = r.read1(65536)
            if not chunk: break
            buf += chunk
            self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk)); self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n"); self.wfile.flush()
        t2 = time.time()
        rec = dict(start=t0, first_byte=t1, end=t2, ms=round((t2 - t0) * 1000, 1), ttfb_ms=round((t1 - t0) * 1000, 1),
                   path=self.path, model=req.get("model"), stream=bool(req.get("stream")), req_bytes=len(body),
                   status=r.status, tag=self.headers.get("x-bench-tag"))
        rec.update(summarize(bytes(buf), r.getheader("content-type") or ""))
        if r.status >= 400: rec["error_body"] = bytes(buf[:300]).decode("utf-8", "replace")
        with lock, open(LOG, "a") as f: f.write(json.dumps(rec) + "\n")
        c.close()


class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


print(f"proxy on 127.0.0.1:{PORT} -> {UP}", flush=True)
S(("127.0.0.1", PORT), H).serve_forever()
