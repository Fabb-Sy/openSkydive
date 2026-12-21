"""Check the voice switch, bridge and WebRTC transport against a second peer on 127.0.0.1.

    bridge/.venv/bin/python qa/replay/gpt_live_loopback.py

Only generated tones and solid colours. No model, keys or desktop devices.
A louder tone trips a test-only energy detector in place of Silero. No speaker is used.
"""

from __future__ import annotations

import asyncio
import base64
import cmath
import io
import json
import math
import sys
from array import array
from pathlib import Path
from unittest.mock import patch

from aiortc import AudioStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import MediaStreamError
from aiortc.rtcicetransport import connection_kwargs
from av import AudioResampler
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bridge"))

from openskydive_bridge.live_openai import GPTLive  # noqa: E402
from openskydive_bridge.fake_agent import FakeAgent
from openskydive_bridge.live_voice import LiveVoice
from openskydive_bridge.protocol import Command
from openskydive_bridge.scope import EveryApp
from openskydive_bridge.session import Session
from openskydive_bridge.speech_detect import SpeechDetector


def local_ice(servers):
    if servers != []:
        raise AssertionError("Both peers must set iceServers=[]")
    return connection_kwargs(servers)


def tone(rate: int, hz: int) -> bytes:
    # 20 ms, an integral number of cycles for both tones.
    return array("h", (int(8000 * math.sin(math.tau * hz * i / rate)) for i in range(rate // 50))).tobytes()


def has_tone(pcm: bytes, rate: int, hz: int) -> bool:
    # Check the expected frequency at the given mono PCM16 rate. Silence,
    # a looped-back copy of the other direction and wrong sample rates fail.
    samples = memoryview(pcm).cast("h")
    step = 1j * math.tau * hz / rate
    return abs(sum(x * cmath.exp(step * i) for i, x in enumerate(samples))) > 500 * len(samples)


class Reply(AudioStreamTrack):
    sent = 0
    hz = 950

    async def recv(self):
        frame = await super().recv()  # aiortc's paced 20 ms mono PCM16 track
        frame.planes[0].update(tone(frame.sample_rate, self.hz))
        self.sent += 1
        return frame


def jpeg(colour: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), colour).save(buf, "JPEG")
    return buf.getvalue()


async def require(predicate, message: str):
    try:
        async with asyncio.timeout(6):
            while not predicate():
                await asyncio.sleep(0.01)
    except TimeoutError:
        raise AssertionError(message) from None


async def run():
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    reply = Reply()
    peer.addTrack(reply)
    channel = None
    close_requested = False
    cuts = 0
    colours = []
    uplink, downlink, leaked = [], [], []
    audio_events = 0
    loop = asyncio.get_running_loop()

    @peer.on("datachannel")
    def connected(dc):
        nonlocal channel, close_requested
        channel = dc

        @dc.on("message")
        def message(data):
            nonlocal close_requested
            if json.loads(data)["type"] == "session.close":
                close_requested = True
                dc.send(json.dumps({"type": "session.closed"}))

        dc.send(json.dumps({"type": "session.started"}))

    async def exchange(payload):
        assert payload["session"]["model"] == "gpt-live-1.2"
        assert payload["session"]["speech_eagerness"] == "low"
        assert payload["session"]["delegation"]["type"] == "client"
        assert payload["transport"]["type"] == "webrtc"
        await peer.setRemoteDescription(RTCSessionDescription(sdp=payload["transport"]["sdp"], type="offer"))
        await peer.setLocalDescription(await peer.createAnswer())
        return {"transport": {"type": "webrtc", "sdp": peer.localDescription.sdp}}

    def emit(event):
        nonlocal audio_events, cuts
        if event.type == "voice_audio":
            audio_events += 1
            pcm = base64.b64decode(event.fields["pcm"])
            if cuts and has_tone(pcm, 24_000, 950):
                leaked.append(loop.time())
            if has_tone(pcm, 24_000, 1450 if cuts else 950):
                downlink.append(loop.time())
        elif event.type == "voice_cut":
            cuts += 1

    async def receive(track):
        mono = AudioResampler(format="s16", layout="mono", rate=16_000)
        try:
            while True:
                frame = await track.recv()
                if track.kind == "audio":
                    for part in mono.resample(frame):
                        if has_tone(bytes(part.planes[0])[:2 * part.samples], 16_000, 500):
                            uplink.append(loop.time())
                else:
                    r, g, b = frame.to_image().getpixel((frame.width // 2, frame.height // 2))
                    colour = "red" if r > 200 and max(g, b) < 60 else "blue" if b > 200 and max(r, g) < 60 else None
                    if colour and colours[-1:] != [colour]:
                        colours.append(colour)
        except MediaStreamError:
            return

    picture = jpeg("red")
    interrupt = False

    async def capture():
        return picture

    def build(hands, emit):
        hands.picture = capture
        voice = LiveVoice(None, hands, emit, detector_factory=lambda: SpeechDetector(min_db=-32))
        voice.providers["gpt-live"] = lambda: GPTLive({}, exchange=exchange, video=hands.screen_enabled())
        return voice

    session = Session(FakeAgent([]), emit, scope=EveryApp(), live_voice=build)

    async def send():
        pcm = tone(16_000, 500)
        low = array("h", (s // 5 for s in memoryview(pcm).cast("h"))).tobytes()
        while True:
            encoded = base64.b64encode(pcm if interrupt else low).decode("ascii")
            await session.handle(Command("voice_pcm", {"pcm": encoded}))
            await asyncio.sleep(0.02)

    def overlapping():
        # Multiple fresh, non-silent blocks arriving in both directions together.
        return len(uplink) >= 8 and len(downlink) >= 8 and min(uplink[-8], downlink[-8]) > loop.time() - 0.3

    async with asyncio.TaskGroup() as tasks:
        @peer.on("track")
        def track_received(track):
            tasks.create_task(receive(track))

        try:
            await session.handle(Command("set_live_voice", {
                "on": True, "voice_provider": "gpt-live", "voice_continuous": True, "voice_screen_idle": True,
            }))
            sender = tasks.create_task(send())
            await require(lambda: channel is not None, "Missing control channel")
            assert channel.label == "oai-events"
            await require(overlapping, "No simultaneous 500 Hz uplink and 950 Hz reply")
            await require(lambda: colours == ["red"], "Missing first red screen")

            interrupt = True
            await require(lambda: cuts == 1, "Local speech did not trigger a playback cut")
            before, sent, heard = audio_events, reply.sent, len(uplink)
            await require(lambda: reply.sent >= sent + 15 and len(uplink) >= heard + 15,
                          "Media stopped flowing during interruption")
            assert audio_events == before, "Playback audio leaked through interruption"
            interrupt = False
            picture = jpeg("blue")
            # Keep sending the interrupted answer well beyond the local end-of-speech decision.
            sent = reply.sent
            await require(lambda: reply.sent >= sent + 35, "Old audio stopped too early")
            assert not leaked, "The old 950 Hz reply came back during the pause"
            reply.hz = 0
            sent = reply.sent
            await require(lambda: reply.sent >= sent + 12, "No quiet interval")
            reply.hz = 1450
            await require(overlapping, "New 1450 Hz reply did not play")
            assert not leaked, "The interrupted reply was replayed before the new one"
            await require(lambda: colours == ["red", "blue"], "Missing change from red to blue")
            sender.cancel()
        finally:
            try:
                async with asyncio.timeout(5):
                    await session.handle(Command("set_live_voice", {"on": False}))
                    await session.close()
            finally:
                await peer.close()

    assert close_requested and channel.readyState == "closed", "Missing session.close or channel shutdown"
    assert peer.connectionState == "closed" and not session.live.on, "Expected quiet local shutdown"
    print("PASS  Two-way WebRTC, cut, continuous uplink, no old tone, new reply, red to blue, close.")


if __name__ == "__main__":
    # aioice normally excludes loopback. Restrict its candidate gathering to this host.
    with patch("aioice.ice.get_host_addresses", return_value=["127.0.0.1"]), \
            patch("aiortc.rtcicetransport.connection_kwargs", local_ice):
        asyncio.run(run())
