"""Runs on the Mac: lets a realtime-brain run on another machine reach Qwen Omni realtime without the key there.

  DASHSCOPE_API_KEY=... DASHSCOPE_REGION=... DASHSCOPE_WORKSPACE_ID=... DEMO_RELAY_TOKEN=... \
    python3 live_relay.py PORT [LOGFILE] [CAP_USD]

The other machine reaches this relay only through an SSH reverse tunnel to the Mac's loopback
(ssh -R 127.0.0.1:R:127.0.0.1:PORT ...), and its bridge runs with
OPENSKYDIVE_QWEN_URL=ws://127.0.0.1:R/api-ws/v1/realtime?model=qwen3.8-omni-flash-realtime and
DASHSCOPE_API_KEY=<token> (live_qwen.address, live_brain.QwenWire, live_qwen.QwenLive). The relay, as key_relay.py does for
OpenRouter:
  - listens on 127.0.0.1 only;
  - takes a connection only on the realtime path for the priced model (live_qwen.MODEL), and only when its bearer
    token equals DEMO_RELAY_TOKEN (compared in constant time);
  - opens the workspace's WebSocket (live_qwen.endpoint) with the key from its own environment and passes
    messages both ways unchanged;
  - adds up each reply's cost from its usage (live_qwen.price) and closes every connection and refuses new ones
    once the total reaches CAP_USD (default 1.5).
One line per connection and per billed reply in LOGFILE: time, event, usd, totals. No bodies, no headers, no key.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bridge"))
from openskydive_bridge import live_qwen  # noqa: E402

PATH = "/api-ws/v1/realtime?model=" + live_qwen.MODEL


class Relay:
    def __init__(self, token: str, key: str, env: dict, log: str | None, cap: float):
        self.token, self.key, self.env, self.log, self.cap = token, key, env, log, cap
        self.region = env["DASHSCOPE_REGION"]
        self.spent = 0.0

    def note(self, **rec) -> None:
        if self.log:
            with open(self.log, "a") as f:
                f.write(json.dumps({"t": time.time(), **rec}) + "\n")

    async def serve(self, client) -> None:
        import websockets

        req = client.request
        given = req.headers.get("Authorization", "").removeprefix("Bearer ")
        if req.path != PATH or not hmac.compare_digest(given.encode(), self.token.encode()):
            self.note(ev="refused", why="path or token")
            await client.close(1008, "refused")
            return
        if self.spent >= self.cap:
            self.note(ev="refused", why="cap", spent=round(self.spent, 6))
            await client.close(1008, "spend cap reached")
            return
        upstream = await websockets.connect(live_qwen.endpoint(self.env),
                                            additional_headers={"Authorization": "Bearer " + self.key},
                                            max_size=None, open_timeout=15)
        self.note(ev="connected", model=live_qwen.MODEL)

        async def up():
            async for msg in client:
                await upstream.send(msg)

        async def down():
            async for msg in upstream:
                try:
                    event = json.loads(msg)
                    usage = (event.get("response") or {}).get("usage") if event.get("type") == "response.done" else None
                except Exception:  # noqa: BLE001
                    usage = None
                if usage and "input_tokens" in usage and "output_tokens" in usage:
                    usd = live_qwen.price(usage, self.region)
                    self.spent += usd
                    self.note(ev="usage", usd=round(usd, 6), spent=round(self.spent, 6),
                              prompt=usage.get("input_tokens"), out=usage.get("output_tokens"))
                await client.send(msg)
                if self.spent >= self.cap:
                    self.note(ev="cap_reached", spent=round(self.spent, 6))
                    return

        tasks = [asyncio.ensure_future(up()), asyncio.ensure_future(down())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await upstream.close()
            await client.close()
            self.note(ev="closed", spent=round(self.spent, 6))


async def main() -> None:
    import websockets

    port = int(sys.argv[1])
    log = sys.argv[2] if len(sys.argv) > 2 else None
    cap = float(sys.argv[3]) if len(sys.argv) > 3 else 1.5
    token, key = os.environ.pop("DEMO_RELAY_TOKEN"), os.environ.pop("DASHSCOPE_API_KEY")
    env = {k: os.environ[k] for k in ("DASHSCOPE_REGION", "DASHSCOPE_WORKSPACE_ID")}
    live_qwen.endpoint(env)  # refuses a bad region or workspace before listening
    relay = Relay(token, key, env, log, cap)
    async with websockets.serve(relay.serve, "127.0.0.1", port, max_size=None):
        print(f"live relay on 127.0.0.1:{port} -> {live_qwen.MODEL}", flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
