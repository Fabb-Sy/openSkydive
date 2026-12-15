"""Measurements for the screen stream. Not collected by pytest; run by hand:

    PYTHONPATH=. python tests/streams/bench_screen.py transport   # no permission needed
    PYTHONPATH=. python tests/streams/bench_screen.py gate        # no permission needed
    PYTHONPATH=. python tests/streams/bench_screen.py live        # needs Screen Recording
    PYTHONPATH=. python tests/streams/bench_screen.py flip        # needs Screen Recording

All times are CLOCK_UPTIME_RAW (same clock as ScreenCaptureKit's display time).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from openskydive.streams import ChangeGate, ScreenStream, detect_change, list_displays, now_ns, point_to_pixel

ROOT = Path(__file__).resolve().parents[2]
FLIPWIN = ROOT / "native" / ".build" / "release" / "skydive-flipwin"
REGION_640 = (200.0, 150.0, 640.0, 640.0)  # on the main display
FLIP_RECT = (420.0, 370.0, 200.0, 200.0)  # inside REGION_640


def stats(xs, unit=1e6):
    a = np.asarray(xs, dtype=np.float64) / unit
    if a.size == 0:
        return "n=0"
    return (f"n={a.size} median={np.median(a):.2f} p95={np.percentile(a, 95):.2f} "
            f"max={a.max():.2f} min={a.min():.2f}")


# -- transport ------------------------------------------------------------------------

_WRITER = r"""
import os, socket, sys, time
mode, size, n, fps = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
buf = bytearray(size)
if mode == "sock":
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect(sys.argv[5]); out = s.sendall
else:
    fd = sys.stdout.fileno()
    def out(b):
        mv = memoryview(b)
        while mv:
            mv = mv[os.write(fd, mv):]
for i in range(n):
    t = time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)
    buf[:8] = t.to_bytes(8, "little")
    out(buf)
    time.sleep(1 / fps)
"""


def _recv_frames(read_into, size, n):
    buf = bytearray(size)
    mv = memoryview(buf)
    lat = []
    for _ in range(n):
        got = 0
        while got < size:
            k = read_into(mv[got:])
            if k == 0:
                return lat
            got += k
        lat.append(now_ns() - int.from_bytes(buf[:8], "little"))
    return lat


def bench_transport(n=200, fps=60):
    sizes = {"640pt@2x 1280x1280": 1280 * 1280 * 4, "full main 3420x2214": 3420 * 2214 * 4}
    for label, size in sizes.items():
        print(f"\n# {label} BGRA, {size / 1e6:.1f} MB/frame, {n} frames at {fps} fps")
        # 1. Whole frame through a pipe.
        p = subprocess.Popen([sys.executable, "-c", _WRITER, "pipe", str(size), str(n), str(fps)],
                             stdout=subprocess.PIPE)
        f = p.stdout
        lat = _recv_frames(f.readinto, size, n)
        p.wait()
        print(f"pipe (writer start -> reader has whole frame) ms: {stats(lat)}")
        # 2. Whole frame through a Unix-domain stream socket.
        path = f"/tmp/osd-bench-{os.getpid()}.sock"
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(path)
        srv.listen(1)
        p = subprocess.Popen([sys.executable, "-c", _WRITER, "sock", str(size), str(n), str(fps), path])
        conn, _ = srv.accept()
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        lat = _recv_frames(conn.recv_into, size, n)
        p.wait()
        conn.close()
        srv.close()
        os.unlink(path)
        print(f"unix socket (same)                               ms: {stats(lat)}")
        # 3. Shared-memory slot + 8-byte wake-up pipe (the real helper, synthetic source).
        w, h = (1280, 1280) if size == 1280 * 1280 * 4 else (3420, 2214)
        for copy in (False, True):
            with ScreenStream(synthetic=(w, h), fps=fps) as s:
                seq, lat = 0, []
                f0 = s.wait_newer(0, 2)
                seq = f0.seq
                while len(lat) < n:
                    fr = s.wait_newer(seq, 2, copy=copy)
                    seq = fr.seq
                    lat.append(fr.read_ns - fr.publish_ns)
            what = "copy out" if copy else "zero-copy view"
            print(f"shm slot, helper published -> Python has frame ({what:14s}) ms: {stats(lat)}")
        # What the helper pays to write one frame into shared memory (one memcpy).
        src = np.ones(size, np.uint8)
        dst = np.empty_like(src)
        t = []
        for _ in range(50):
            a = now_ns()
            np.copyto(dst, src)
            t.append(now_ns() - a)
        print(f"one memcpy of the frame (reference)              ms: {stats(t)}")


# -- change gate ----------------------------------------------------------------------

def bench_gate(reps=100):
    rng = np.random.default_rng(0)
    for (w, h) in [(1280, 1280), (3420, 2214), (640, 640)]:
        base = rng.integers(0, 256, size=(h, w, 4), dtype=np.uint8)
        small = base.copy()
        small[h // 2:h // 2 + 40, w // 3:w // 3 + 40, 0] ^= 0xFF
        full = base ^ 1
        print(f"\n# {w}x{h}")
        for step in (1, 2, 4, 8):
            for thr in (0, 16):
                parts = []
                for label, b in [("same", base.copy()), ("40px block", small), ("all", full)]:
                    detect_change(base, b, thr, step)
                    t = []
                    for _ in range(reps):
                        a = now_ns()
                        detect_change(base, b, thr, step)
                        t.append(now_ns() - a)
                    parts.append(f"{label}: med {np.median(t) / 1e6:.3f} p95 {np.percentile(t, 95) / 1e6:.3f}")
                print(f"step={step} thr={thr:2d}  " + " | ".join(parts) + " ms")


# -- live -----------------------------------------------------------------------------

def cpu_seconds(pid: int) -> float:
    out = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    if not out:
        return float("nan")
    parts = out.split(":")
    return sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))


def pid_of(name: str) -> int | None:
    out = subprocess.run(["pgrep", "-x", name], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


class FlipWin:
    def __init__(self, rect):
        self.p = subprocess.Popen([str(FLIPWIN), "--rect", ",".join(str(v) for v in rect)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        assert self.p.stdout.readline().strip() == "ready"

    def cmd(self, s):
        self.p.stdin.write(s + "\n")
        self.p.stdin.flush()

    def close(self):
        self.cmd("q")
        self.p.wait(timeout=2)


def run_live(label, seconds=10.0, **kw):
    sys_pids = {n: pid_of(n) for n in ("WindowServer", "replayd")}
    with ScreenStream(fps=60, **kw) as s:
        cpid = s.info["pid"]
        print(f"\n# {label}: {s.width}x{s.height} px, region {s.region} pt, scale {s.scale}, helper pid {cpid}")
        f = s.wait_newer(0, 3)
        assert f is not None, "no frame"
        c0 = {n: cpu_seconds(p) for n, p in sys_pids.items() if p}
        h0, t0 = cpu_seconds(cpid), time.monotonic()
        seq0, seen0 = f.seq, s.frames_seen
        caps, arr_iv, disp2arr, arr2pub, pub2read, arr2read, disp2read, gaps = [], [], [], [], [], [], [], 0
        seq = f.seq
        gate = ChangeGate(step=4)
        gate_t = []
        while time.monotonic() - t0 < seconds:
            fr = s.wait_newer(seq, 1, copy=False)
            if fr is None:
                continue
            gaps += fr.seq - seq - 1
            seq = fr.seq
            caps.append(fr.capture_ns)
            arr_iv.append(fr.arrival_ns)
            disp2arr.append(fr.arrival_ns - fr.capture_ns)
            arr2pub.append(fr.publish_ns - fr.arrival_ns)
            pub2read.append(fr.read_ns - fr.publish_ns)
            arr2read.append(fr.read_ns - fr.arrival_ns)
            disp2read.append(fr.read_ns - fr.capture_ns)
        el = time.monotonic() - t0
        h1 = cpu_seconds(cpid)
        c1 = {n: cpu_seconds(p) for n, p in sys_pids.items() if p}
        delivered = s.frames_seen - seen0
        # Same loop again, now copying each frame and running the gate on it.
        cp, t1 = [], time.monotonic()
        while time.monotonic() - t1 < 3:
            fr = s.wait_newer(seq, 1, copy=True)
            if fr is None:
                continue
            seq = fr.seq
            cp.append(fr.read_ns - fr.arrival_ns)
            a = now_ns()
            gate.update(fr.pixels)
            gate_t.append(now_ns() - a)
    iv = np.diff(caps)
    print(f"delivered by SCK: {delivered / el:.1f} fps ({delivered} frames in {el:.1f} s); "
          f"read by Python: {len(caps) / el:.1f} fps; skipped seqs {gaps}")
    print(f"frame interval, SCK display time  ms: {stats(iv)}")
    print(f"frame interval, helper arrival    ms: {stats(np.diff(arr_iv))}")
    print(f"display time -> helper arrival    ms: {stats(disp2arr)}  (negative = frame arrives before it is on glass)")
    print(f"arrival -> published in shm       ms: {stats(arr2pub)}")
    print(f"published -> read (zero-copy)     ms: {stats(pub2read)}")
    print(f"arrival -> available in Python    ms: {stats(arr2read)}")
    print(f"display time -> avail. in Python  ms: {stats(disp2read)}")
    print(f"arrival -> copied out in Python   ms: {stats(cp)}")
    print(f"gate (step 4) on copied frames    ms: {stats(gate_t)}")
    print(f"CPU helper: {100 * (h1 - h0) / el:.1f}% of one core; " + ", ".join(
        f"{n}: {100 * (c1[n] - c0[n]) / el:.1f}%" for n in c1))
    return sys_pids


def bench_live():
    print(list_displays())
    win = FlipWin(FLIP_RECT)
    win.cmd("a 2")  # 250 Hz timer: content changes on every refresh so every frame is delivered
    time.sleep(0.5)
    try:
        # Baseline: the animating window alone, no capture.
        sys_pids = {n: pid_of(n) for n in ("WindowServer", "replayd")}
        c0 = {n: cpu_seconds(p) for n, p in sys_pids.items() if p}
        time.sleep(5)
        c1 = {n: cpu_seconds(p) for n, p in sys_pids.items() if p}
        print("baseline without capture: " + ", ".join(f"{n}: {100 * (c1[n] - c0[n]) / 5:.1f}%" for n in c1))
        run_live("640-pt region, native 2x", region=REGION_640)
        run_live("640-pt region, 1x", region=REGION_640, scale=1.0)
        run_live("full main display, native 2x", display=1)
        run_live("full main display, 1x", display=1, scale=1.0)
    finally:
        win.close()


def bench_flip(n=60, **kw):
    win = FlipWin(FLIP_RECT)
    colours = ["ff0000", "0000ff"]
    try:
        with ScreenStream(fps=60, **kw) as s:
            cx, cy = point_to_pixel(FLIP_RECT[0] + FLIP_RECT[2] / 2, FLIP_RECT[1] + FLIP_RECT[3] / 2,
                                    s.region, s.scale)
            print(f"\n# flip test, {s.width}x{s.height} px, probe pixel ({cx},{cy})")

            def is_red(fr):
                b, g, r, _ = fr.pixels[cy, cx]
                return r > 128 and b < 128

            win.cmd("c " + colours[1])
            win.p.stdout.readline()
            time.sleep(0.3)
            rng = np.random.default_rng(1)
            e2e, e2cap, e2arr, arr2read, call = [], [], [], [], []
            for i in range(n):
                want_red = i % 2 == 0
                seq = s.latest_seq
                sent = now_ns()
                win.cmd("c " + colours[0 if want_red else 1])
                while True:
                    fr = s.wait_newer(seq, 1, copy=False)
                    if fr is None:
                        raise RuntimeError("no frame after flip")
                    seq = fr.seq
                    if is_red(fr) == want_red:
                        break
                _, t_before, t_after = win.p.stdout.readline().split()
                t_before = int(t_before)
                e2e.append(fr.read_ns - t_before)
                e2cap.append(fr.capture_ns - t_before)
                e2arr.append(fr.arrival_ns - t_before)
                arr2read.append(fr.read_ns - fr.arrival_ns)
                call.append(int(t_after) - t_before)
                time.sleep(0.1 + rng.random() * 0.1)  # de-phase from the display refresh
            print(f"flip call -> first frame in Python with new colour ms: {stats(e2e)}")
            print(f"flip call -> that frame's SCK display time      ms: {stats(e2cap)}")
            print(f"flip call -> frame arrives in helper            ms: {stats(e2arr)}")
            print(f"helper arrival -> available in Python           ms: {stats(arr2read)}")
            print(f"flip call itself (set colour + CATransaction.flush) ms: {stats(call)}")
    finally:
        win.close()


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "transport"
    if what == "transport":
        bench_transport()
    elif what == "gate":
        bench_gate()
    elif what == "live":
        bench_live()
    elif what == "flip":
        bench_flip(region=REGION_640)
        bench_flip(display=1)
