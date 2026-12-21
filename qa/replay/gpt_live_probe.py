"""Optional, billable GPT-Live-1.2 probe using two synthetic phrases and solid colours.

    bridge/.venv/bin/python qa/replay/gpt_live_probe.py          # offline help
    bridge/.venv/bin/python qa/replay/gpt_live_probe.py --live   # one paid session

Requires OPENAI_API_KEY in the environment and local macOS say (Samantha)
or espeak. No desktop, microphone, speaker, user files or task agent.
The client has a 40 s deadline including setup and shutdown, no retries.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bridge"))

SILENCE = bytes(640)  # 20 ms, 16 kHz, mono PCM16
PROMPTS = ("Count from one to twenty slowly, one number at a time.",
           "Stop counting. What color fills the screen now? Say just the color.")


def active(pcm: bytes) -> bool:
    samples = memoryview(pcm).cast("h")
    return sum(s * s for s in samples) > 250 ** 2 * len(samples)


def speech(text: str) -> list[bytes]:
    """Render a fixed prompt locally to a private temporary file, then remove it."""
    import av

    with tempfile.TemporaryDirectory() as folder:
        if sys.platform == "darwin":
            path = Path(folder) / "prompt.aiff"
            command = ["/usr/bin/say", "-v", "Samantha", "-o", str(path), text]
        else:
            path = Path(folder) / "prompt.wav"
            binary = shutil.which("espeak-ng") or shutil.which("espeak")
            if not binary:
                raise FileNotFoundError
            command = [binary, "-v", "en-us", "-w", str(path), text]
        subprocess.run(command, env={"PATH": os.defpath}, check=True, timeout=10,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        convert = av.AudioResampler(format="s16", layout="mono", rate=16_000)
        pcm = bytearray()
        with av.open(str(path)) as clip:
            for frame in clip.decode(audio=0):
                for part in convert.resample(frame):
                    pcm.extend(bytes(part.planes[0])[:2 * part.samples])
    blocks = [bytes(pcm[i:i + 640]).ljust(640, b"\x00") for i in range(0, len(pcm), 640)]
    voiced = [i for i, block in enumerate(blocks) if active(block)]
    if not voiced or len(blocks) > 400:
        raise ValueError("Invalid synthetic speech")
    return blocks[voiced[0]:voiced[-1] + 1]


def picture(colour: str) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (480, 270), colour).save(buf, "JPEG")
    return buf.getvalue()


def quiet_start(received, start):
    """Start of 300 ms of decoded quiet PCM. Missing packets alone never count."""
    samples = 0
    previous = start
    for when, n, loud in received:
        if when < start:
            continue
        if loud or when - previous > 0.1:
            samples = 0
        previous = when
        if not loud:
            if not samples:
                first = when
            samples += n
            if samples >= 7200:  # 24 kHz
                return first
    return None


async def probe(backend, prompts, colours, frames):
    # Keep the downlink unmuted in memory. Calling interrupt_playback here
    # would measure our own mute switch instead of the remote stream.
    received, injected = [], []
    transcripts = {"heard": "", "said": ""}
    closed = False

    async def emit(event):
        nonlocal closed
        if event.kind == "audio":
            received.append((time.monotonic(), len(event.data) // 2, active(event.data)))
        elif event.kind in transcripts:
            transcripts[event.kind] = (transcripts[event.kind] + event.text.lower())[-512:]
        elif event.kind == "closed":
            closed = True

    phase = 0
    before = None
    next_frame = next_audio = 0.0

    async def tick(pcm=SILENCE):
        nonlocal next_frame, next_audio, before
        if closed:
            raise ConnectionError
        now = time.monotonic()
        if now >= next_frame:
            if phase and before is None:
                before = await backend.outbound_packets()
            await backend.frame(frames[phase])
            next_frame = time.monotonic() + 1.0  # keep the cap across the colour switch
        if phase and active(pcm):
            injected.append(time.monotonic())
        await backend.audio(pcm)
        next_audio = max(next_audio + 0.02, now + 0.01)
        await asyncio.sleep(next_audio - time.monotonic())

    await backend.open("", (), emit)
    next_audio = time.monotonic()
    for _ in range(10):
        await tick()
    for pcm in prompts[0]:
        await tick(pcm)
    first_end = time.monotonic()
    for _ in range(350):
        await tick()
        now = time.monotonic()
        recent = [t for t, _, loud in received if loud and t >= max(first_end, now - 0.3)]
        if len(recent) >= 8 and now - recent[-1] < 0.04:
            # Only inject the interruption into an active stream.
            transcripts = {"heard": "", "said": ""}
            phase = 1
            for pcm in prompts[1]:
                await tick(pcm)
            second_end = time.monotonic()
            for _ in range(300):
                await tick()
            break
    if closed:
        raise ConnectionError
    packets = await backend.outbound_packets()
    loud = [t for t, _, signal in received if signal and t >= first_end]
    result = {
        "audio_rtp_packets_sent": int(packets["audio"]),
        "video_rtp_packets_sent": int(packets["video"]),
        "first_active_rx_ms_from_prompt_end": round(1000 * (loud[0] - first_end)) if loud else None,
        "interrupt_injected": bool(injected),
    }
    if injected:
        quiet = quiet_start(received, injected[0])
        after = next((t for t in loud if quiet and t >= max(second_end, quiet + 0.3)), None)
        said = re.findall(r"[a-z]+", transcripts["said"])
        result.update(
            video_rtp_packets_since_colour_switch=int(packets["video"] - before["video"]) if before else 0,
            overlapping_active_input_blocks=sum(any(t <= rx < t + 0.02 for rx in loud) for t in injected),
            quiet_start_ms_from_interrupt=round(1000 * (quiet - injected[0])) if quiet else None,
            active_rx_after_gap_ms_from_question_end=round(1000 * (after - second_end)) if after else None,
            stop_in_input_transcript=bool(re.search(r"\bstop\b", transcripts["heard"])) if transcripts["heard"] else None,
            new_colour_in_output_transcript=colours[1] in said if said else None,
            old_colour_in_output_transcript=colours[0] in said if said else None,
        )
    return result


async def session(backend, prompts, colours, frames):
    async with asyncio.timeout(40):
        try:
            async with asyncio.timeout(36):
                return await probe(backend, prompts, colours, frames)
        finally:
            await backend.close()


def main(args):
    if args != ["--live"]:
        print(__doc__)
        return 0 if args in ([], ["-h"], ["--help"]) else 2
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        print("No session opened. Set OPENAI_API_KEY in the environment to opt in.")
        return 2
    # Keep provider errors, SDP, raw transcripts and any credentials out of output.
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        from openskydive_bridge.live_openai import GPTLive, SessionRefused, installed

        if not installed() or not callable(getattr(GPTLive, "outbound_packets", None)):
            raise ImportError
        prompts = [speech(text) for text in PROMPTS]
        colours = random.sample(["red", "blue", "yellow", "green"], 2)
        frames = [picture(c) for c in colours]
        backend = GPTLive({"OPENAI_API_KEY": key}, video=True)
    except Exception:
        print("No session opened. Check the bridge dependencies and local speech synthesizer.")
        return 2
    try:
        result = asyncio.run(session(backend, prompts, colours, frames))
    except SessionRefused as exc:
        code = getattr(exc, "status", None)
        print(f"SessionRefused HTTP {code}" if type(code) is int and 100 <= code <= 599 else "SessionRefused")
        return 1
    except TimeoutError:
        print("SessionTimeout")
        return 1
    except ConnectionError:
        print("SessionConnectionError")
        return 1
    except Exception:
        print("SessionOrMediaError")
        return 1
    print(json.dumps(result, indent=2))
    print("RTP counts show sends only. Overlap counts active 20 ms input blocks with active audio arriving.")
    print("Quiet means 300 ms of low-level audio. A pause can be natural. Transcript matches are hints only.")
    print("A null value means no measurement. No speech was played locally.")
    return 0 if (result["interrupt_injected"] and result["audio_rtp_packets_sent"] > 0
                 and result["video_rtp_packets_since_colour_switch"] > 0) else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
