"""Continuous macOS screen stream backed by the ``skydive-capture`` helper.

The helper (``native/``) runs a ScreenCaptureKit stream and writes every frame into a
POSIX shared-memory object that holds a small ring of frame slots. This module maps that
object read-only and exposes the newest frame as a NumPy array, without any copy across
the process boundary. A pipe from the helper carries one 8-byte sequence number per frame
so :meth:`ScreenStream.wait_newer` can block in ``select`` instead of polling.

Times are ``CLOCK_UPTIME_RAW`` nanoseconds (``time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)``),
the same clock as ``mach_absolute_time`` and ScreenCaptureKit's display time.
"""

from __future__ import annotations

import json
import mmap
import os
import secrets
import select
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import _posixshmem
import numpy as np

# Shared-memory layout; must match native/Sources/skydive-capture/main.swift.
MAGIC = 0x4644534F
VERSION = 2
_SLOT_TABLE = 128
_SLOT_META = 48
# uint64 indices into the header
_U64_SLOT_OFFSET, _U64_SLOT_STRIDE = 4, 5
_U64_LATEST_SEQ, _U64_FRAMES_SEEN = 12, 14
# uint64 indices inside one slot's meta record
_GEN, _SEQ, _DISPLAY_NS, _PUBLISH_NS, _ARRIVAL_NS, _PTS_NS = 0, 1, 2, 3, 4, 5
_META_FIELDS = 6

# Built by native/build.sh. The app bundle carries the Screen Recording grant.
DEFAULT_HELPER = (
    Path(__file__).resolve().parents[2] / "native" / "dist" / "SkydiveCapture.app" / "Contents" / "MacOS" / "skydive-capture"
)


def now_ns() -> int:
    """Current time on the clock used by frame timestamps."""
    return time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)


def helper_path() -> Path:
    return Path(os.environ.get("OPENSKYDIVE_CAPTURE_HELPER", DEFAULT_HELPER))


class ScreenCaptureError(RuntimeError):
    """The helper failed to start or stopped."""


class ScreenRecordingPermissionError(ScreenCaptureError, PermissionError):
    """ScreenCaptureKit refused: Screen Recording permission is missing."""


@dataclass(frozen=True)
class Frame:
    """One captured frame.

    ``pixels`` is ``(height, width, 4)`` uint8 in BGRA order. ``region`` is the captured
    area in global screen points (top-left origin, the coordinate space of the driver's
    ``click(at=...)``); ``scale`` is frame pixels per screen point along x and y.
    """

    pixels: np.ndarray
    seq: int
    # ScreenCaptureKit's own timestamp (SCStreamFrameInfo.displayTime; equals the buffer's
    # presentation time). Measured on macOS 26 it is the display refresh at which the frame
    # goes on glass: usually 0-16 ms *after* the helper already has the frame, so
    # read_ns - capture_ns is often negative. Use arrival_ns for transport delay.
    capture_ns: int
    arrival_ns: int  # when the helper's sample handler received it
    pts_ns: int  # the sample buffer's presentation timestamp (host clock)
    publish_ns: int  # when the helper finished writing it to shared memory
    read_ns: int  # when this process got it
    region: tuple[float, float, float, float]
    scale: tuple[float, float]
    display_id: int
    _stream: "ScreenStream | None" = None
    _slot: int = -1
    _gen: int = -1

    def intact(self) -> bool:
        """For a zero-copy frame (``copy=False``): True while the helper has not reused its slot."""
        if self._stream is None:
            return True
        return self._stream._slot_meta(self._slot)[_GEN] == self._gen

    def to_point(self, px: float, py: float) -> tuple[float, float]:
        return pixel_to_point(px, py, self.region, self.scale)


def pixel_to_point(
    px: float, py: float, region: tuple[float, float, float, float], scale: tuple[float, float]
) -> tuple[float, float]:
    """Map a pixel position in a frame to a global screen point (top-left origin).

    Integer ``(px, py)`` names a pixel and maps to that pixel's centre; fractional values
    are positions in continuous pixel space where pixel ``i`` spans ``[i, i + 1)``.
    """
    return (region[0] + (px + 0.5) / scale[0], region[1] + (py + 0.5) / scale[1])


def point_to_pixel(
    x: float, y: float, region: tuple[float, float, float, float], scale: tuple[float, float]
) -> tuple[int, int]:
    """Inverse of :func:`pixel_to_point`: the pixel whose area contains the screen point."""
    return (int(np.floor((x - region[0]) * scale[0])), int(np.floor((y - region[1]) * scale[1])))


def list_displays(helper: Path | None = None) -> list[dict]:
    """Active displays with their global bounds in points (no Screen Recording needed)."""
    out = subprocess.run([str(helper or helper_path()), "--list-displays"], check=True, capture_output=True)
    return json.loads(out.stdout)


class ScreenStream:
    """Start the capture helper and read the newest frame.

    ``region`` is ``(x, y, w, h)`` in global screen points. One stream covers one display:
    ``display`` is a CoreGraphics display id (default: the display holding the centre of
    ``region``, else the main display) and ``region`` is clipped to that display; the
    clipped region is in :attr:`region`. ``scale`` is output pixels per point (default: the display's native
    backing scale). ScreenCaptureKit only delivers a new frame when the screen changed, so
    a static screen produces no new sequence numbers. Pixels are BGRA in the display's
    colour space (not converted to sRGB).
    """

    def __init__(
        self,
        region: tuple[float, float, float, float] | None = None,
        display: int | None = None,
        fps: int = 60,
        scale: float | None = None,
        cursor: bool = False,
        slots: int = 3,
        helper: Path | str | None = None,
        synthetic: tuple[int, int] | None = None,
        start_timeout: float = 10.0,
    ):
        self._args = [str(helper or helper_path()), "--fps", str(fps), "--slots", str(slots)]
        if region is not None:
            self._args += ["--rect", ",".join(repr(float(v)) for v in region)]
        if display is not None:
            self._args += ["--display", str(int(display))]
        if scale is not None:
            self._args += ["--scale", repr(float(scale))]
        if cursor:
            self._args.append("--cursor")
        if synthetic is not None:
            self._args += ["--synthetic", f"{synthetic[0]}x{synthetic[1]}"]
        self._start_timeout = start_timeout
        self._proc: subprocess.Popen | None = None
        self._mm: mmap.mmap | None = None
        self.info: dict = {}

    # -- lifecycle -------------------------------------------------------------------

    def start(self) -> "ScreenStream":
        name = f"/osd{os.getpid()}_{secrets.token_hex(4)}"  # macOS limit: 31 chars
        self._proc = subprocess.Popen(
            self._args + ["--shm", name],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            self.info = self._read_handshake()
            fd = _posixshmem.shm_open(name, os.O_RDONLY, 0)
            try:
                self._mm = mmap.mmap(fd, self.info["size"], mmap.MAP_SHARED, mmap.PROT_READ)
            finally:
                os.close(fd)
                _posixshmem.shm_unlink(name)  # the mapping stays valid; nothing leaks on a crash
        except BaseException:
            self.close()
            raise
        self._map_header()
        self._notify_fd = self._proc.stdout.fileno()
        os.set_blocking(self._notify_fd, False)
        return self

    def _read_handshake(self) -> dict:
        fd = self._proc.stdout.fileno()
        deadline = time.monotonic() + self._start_timeout
        line = b""
        while not line.endswith(b"\n"):
            left = deadline - time.monotonic()
            if left <= 0:
                raise ScreenCaptureError(f"capture helper did not start within {self._start_timeout} s")
            r, _, _ = select.select([fd], [], [], left)
            if r:
                b = os.read(fd, 1)  # byte by byte: binary notifications follow the line
                if not b:
                    self._raise_helper_error()
                line += b
        return json.loads(line)

    def _raise_helper_error(self):
        try:
            self._proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        err = self._proc.stderr.read().decode(errors="replace").strip()
        try:
            obj = json.loads(err.splitlines()[-1])
        except (ValueError, IndexError):
            obj = {"error": "exit", "message": err}
        # TCC records the resolved executable path; SwiftPM's .build/release is a symlink.
        real = os.path.realpath(self._args[0])
        msg = f"{obj.get('message')} [helper: {real}, exit {self._proc.returncode}]"
        if obj.get("error") == "permission":
            raise ScreenRecordingPermissionError(msg)
        raise ScreenCaptureError(msg)

    def _map_header(self):
        mm = self._mm
        h32 = np.frombuffer(mm, np.uint32, count=8, offset=0)
        if h32[0] != MAGIC or h32[1] != VERSION:
            raise ScreenCaptureError("shared memory header mismatch")
        self.width, self.height, bpr, _fmt, self.slots, self.display_id = (int(v) for v in h32[2:8])
        if bpr != self.width * 4:
            raise ScreenCaptureError("unexpected row stride")
        self._u64 = np.frombuffer(mm, np.uint64, count=16, offset=0)
        f64 = np.frombuffer(mm, np.float64, count=6, offset=48)
        self.region = tuple(float(v) for v in f64[:4])
        self.scale = (float(f64[4]), float(f64[5]))
        self._meta = np.frombuffer(mm, np.uint64, count=_META_FIELDS * self.slots, offset=_SLOT_TABLE).reshape(self.slots, _META_FIELDS)
        off, stride = int(self._u64[_U64_SLOT_OFFSET]), int(self._u64[_U64_SLOT_STRIDE])
        self._views = [
            np.ndarray((self.height, self.width, 4), np.uint8, buffer=mm, offset=off + i * stride)
            for i in range(self.slots)
        ]

    def close(self):
        p, self._proc = self._proc, None
        if p is not None:
            try:
                p.stdin.close()  # the helper exits on stdin EOF
                p.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                p.kill()
                p.wait()
            for f in (p.stdout, p.stderr):
                f.close()
        # Views into the mapping may still be held by callers' zero-copy frames, so the
        # mapping itself is left to the garbage collector.
        self._mm = None

    def __enter__(self) -> "ScreenStream":
        return self.start()

    def __exit__(self, *exc):
        self.close()

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    # -- reading ---------------------------------------------------------------------

    @property
    def latest_seq(self) -> int:
        return int(self._u64[_U64_LATEST_SEQ])

    @property
    def frames_seen(self) -> int:
        """Complete frames the helper received (equals latest_seq unless the source restarts)."""
        return int(self._u64[_U64_FRAMES_SEEN])

    def _slot_meta(self, slot: int) -> np.ndarray:
        return self._meta[slot].copy()  # one snapshot of the four fields

    def latest(self, copy: bool = True) -> Frame | None:
        """The newest complete frame, or None before the first one.

        With ``copy=False`` the pixels are a view into shared memory, valid until the helper
        reuses that slot ``slots - 1`` frames later; check :meth:`Frame.intact` after use.
        """
        for _ in range(16):
            seq = self.latest_seq
            if seq == 0:
                return None
            slot = (seq - 1) % self.slots
            m = self._slot_meta(slot)
            gen = int(m[_GEN])
            if gen & 1 or int(m[_SEQ]) != seq:
                continue  # the writer has moved on to this slot; take the newer frame
            px = self._views[slot]
            if copy:
                px = px.copy()
            if int(self._meta[slot, _GEN]) != gen:
                continue  # torn while copying
            return Frame(
                pixels=px,
                seq=seq,
                capture_ns=int(m[_DISPLAY_NS]),
                arrival_ns=int(m[_ARRIVAL_NS]),
                pts_ns=int(m[_PTS_NS]),
                publish_ns=int(m[_PUBLISH_NS]),
                read_ns=now_ns(),
                region=self.region,
                scale=self.scale,
                display_id=self.display_id,
                _stream=None if copy else self,
                _slot=slot,
                _gen=gen,
            )
        raise ScreenCaptureError("could not read a stable frame (writer too fast for reader)")

    def _drain(self):
        try:
            while True:
                b = os.read(self._notify_fd, 65536)
                if not b:
                    self._raise_helper_error()
                if len(b) < 65536:
                    return
        except BlockingIOError:
            return

    def wait_newer(self, seq: int, timeout: float | None = None, copy: bool = True) -> Frame | None:
        """Block until a frame with sequence number > ``seq`` exists; return the newest one.

        Returns None on timeout. Raises :class:`ScreenCaptureError` if the helper exits.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            self._drain()
            if self.latest_seq > seq:
                f = self.latest(copy=copy)
                if f is not None and f.seq > seq:
                    return f
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                return None
            select.select([self._notify_fd], [], [], left)
