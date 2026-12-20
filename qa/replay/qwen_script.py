"""Loopback-free scripted DashScope peer. No keys, devices, model or speech recognition."""
import asyncio
import base64
import json

from openskydive_bridge.live_qwen import QwenLive


class Peer:
    def __init__(self, language, native=False):
        self.events = asyncio.Queue()
        self.turn = -1 if native else 0
        self.words = ("请读第一行", "改成读第二行") if language == "zh" else ("Read the first row", "Read the second row")

    def push(self, kind, **fields):
        self.events.put_nowait(json.dumps(dict(type=kind, **fields)))

    async def send(self, raw):
        kind = json.loads(raw)["type"]
        if kind == "session.update":
            self.push("session.updated")
        elif kind == "input_audio_buffer.commit":
            self.turn += 1
            self.push("input_audio_buffer.committed", item_id=str(self.turn))
            self.push("conversation.item.input_audio_transcription.completed", item_id=str(self.turn),
                      transcript=self.words[max(0, self.turn-1)])
        elif kind == "response.create":
            self.push("response.created", response={"id": str(self.turn)})
            if self.turn == 0:
                self.push("response.function_call_arguments.done", call_id="start", name="start_task",
                          response_id="0", arguments=json.dumps({"text": self.words[0]}))
                self.done()
            elif self.turn == 1:
                self.push("response.audio.delta", response_id="1", delta=base64.b64encode(bytes(48000)).decode())
            else:
                self.push("response.function_call_arguments.done", call_id="change", name="steer",
                          response_id="2", arguments=json.dumps({"text": self.words[1]}))
                self.done()
        elif kind == "response.cancel":
            self.done()

    def done(self):
        self.push("response.done", response={"id": str(self.turn), "usage": {"input_tokens": 0, "output_tokens": 0}})

    async def recv(self):
        return await self.events.get()

    def __aiter__(self):
        return self

    __anext__ = recv

    async def close(self):
        pass


class ScriptedQwen(QwenLive):
    def __init__(self, language, native=False):
        super().__init__({"DASHSCOPE_REGION": "cn-beijing"})
        self.language = language
        self.native = native

    async def _connect(self):
        return Peer(self.language, self.native)
