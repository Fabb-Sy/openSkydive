"""What the planner sees: a trimmed accessibility tree plus, when useful, a small screenshot.

The driver (``computer_use``) already renders the tree as model-oriented text with a number per
element (``7 删除 | 8 全部清除``, ``4 text "..."``). We keep that format, drop the sections
the planner never acts on (native notes, read notes, secondary-action lists, help text), and cap
the size. Element identifiers are those numbers, kept as opaque strings; the set of them is
recorded so the planner can reject an identifier the observation did not contain.
"""

from __future__ import annotations

import hashlib
import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

# Measured (see README "Planner"): Calculator 1.6 k chars raw, a small web form in Safari and a
# Finder window a few k. 6000 chars is ~1.5-2 k tokens and keeps every element of those apps.
TREE_CAP_CHARS = 6000
# Screenshot long side sent to the model. 1024 px is ~1000-1400 image tokens.
IMAGE_LONG_SIDE = 1024
# Fewer actionable elements than this and the tree is "thin": the screenshot carries the step.
THIN_TREE_ELEMENTS = 8

_DROP_SECTION = re.compile(r"^(Native notes|Read notes|Menus unexpanded|Observation coverage|Directory (partial|incomplete))")
_DROP_LINE = re.compile(r"^\s*(Help:|Secondary Actions|Tree: |AX: |Reported input window|Current window|\d+:$)")
_SELECTOR = re.compile(r"computer\.app\('([^']+)'\)")
_HINT = re.compile(r";\s*computer\.app\(.*$|,? Secondary Actions: .*$|, Value: \"\"|, Minimum: 0, Maximum: 0")
# An element number: at the start of a (tab-indented) line, optionally after "Region: "-style
# prefixes, or after " | " inside a grouped "Elements [...]" line; followed by a space.
_ID = re.compile(r"(?:^\t*(?:[A-Za-z][A-Za-z ]*: )?|\| )(\d+)(?= )")


@dataclass
class Observation:
    """One look at the screen.

    ``tree``: compact tree text, ``elements``: identifiers present in it, ``image_png``: the
    downscaled screenshot (or None), ``frame``: the full-resolution frame the image came from,
    for the resolver (anything with ``.pixels`` BGRA and ``.to_point(px, py)``).
    """

    tree: str
    elements: frozenset[str]
    app: str = ""
    raw_tree_chars: int = 0
    # The driver's app selector from the tree header ("instance:...:18"); element numbers are
    # bound to it within one driver session.
    selector: str = ""
    image_png: bytes | None = None
    image_size: tuple[int, int] | None = None
    frame: Any = None
    notes: list[str] = field(default_factory=list)

    def element_id(self, number: str) -> str:
        """The executor's element identifier: ``"<app selector>#<number>"`` (number alone if no selector)."""
        return f"{self.selector}#{number}" if self.selector else number

    @property
    def thin(self) -> bool:
        return len(self.elements) < THIN_TREE_ELEMENTS

    def fingerprint(self) -> str:
        """Changes when the tree text or the screenshot changes (for the repeat detector)."""
        h = hashlib.sha256(self.tree.encode())
        if self.image_png is not None:
            h.update(self.image_png)
        return h.hexdigest()[:16]

    def summary(self) -> dict:
        """For the transcript: sizes and hashes, never the screenshot itself."""
        return {
            "app": self.app,
            "tree_chars": len(self.tree),
            "raw_tree_chars": self.raw_tree_chars,
            "elements": len(self.elements),
            "tree_sha": hashlib.sha256(self.tree.encode()).hexdigest()[:12],
            "image": None if self.image_png is None else {
                "size": self.image_size, "bytes": len(self.image_png),
                "sha": hashlib.sha256(self.image_png).hexdigest()[:12]},
        }


def compact_tree(raw: str, cap: int = TREE_CAP_CHARS) -> tuple[str, frozenset[str]]:
    """Trim the driver's tree text and collect the element identifiers that survive."""
    out, skipping = [], False
    for line in raw.splitlines():
        if not line.strip():
            skipping = False
            continue
        if not line.startswith("\t") and _DROP_SECTION.match(line):
            skipping = True
            continue
        if skipping and line.startswith("\t"):
            continue
        skipping = False
        if _DROP_LINE.match(line):
            continue
        out.append(_HINT.sub("", line))
    text, kept = "", []
    for i, line in enumerate(out):
        if len(text) + len(line) + 1 > cap:
            kept.append(f"... ({len(out) - i} more lines trimmed)")
            break
        kept.append(line)
        text += line + "\n"
    text = "\n".join(kept)
    ids = set()
    for line in kept:
        if line.startswith("..."):
            continue
        for part in line.split(" | ") if " | " in line else [line]:
            m = _ID.match(part) or _ID.match("| " + part.lstrip("\t"))
            if m:
                ids.add(m.group(1))
    return text, frozenset(ids)


# ---- screenshot ------------------------------------------------------------------------------

def downscale(pixels: np.ndarray, long_side: int = IMAGE_LONG_SIDE) -> np.ndarray:
    """BGRA/BGR frame to an RGB array whose longer side is at most ``long_side`` (box filter)."""
    h, w = pixels.shape[:2]
    f = max(1, -(-max(h, w) // long_side))  # integer factor, ceil
    h2, w2 = h // f, w // f
    rgb = pixels[: h2 * f, : w2 * f, 2::-1].astype(np.uint16)
    rgb = rgb.reshape(h2, f, w2, f, 3).mean(axis=(1, 3))
    return np.ascontiguousarray(rgb.astype(np.uint8))


def encode_png(rgb: np.ndarray) -> bytes:
    """Minimal PNG encoder (RGB8), so the base install needs no imaging library."""
    h, w, _ = rgb.shape
    raw = np.empty((h, w * 3 + 1), dtype=np.uint8)
    raw[:, 0] = 0
    raw[:, 1:] = rgb.reshape(h, w * 3)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw.tobytes(), 6)) + chunk(b"IEND", b""))


def decode_png_size(png: bytes) -> tuple[int, int]:
    """(width, height) from a PNG header."""
    return struct.unpack(">II", png[16:24])


# ---- observers -------------------------------------------------------------------------------

def make_observation(raw_tree: str, frame: Any = None, *, app: str = "", screenshot: str = "always",
                     cap: int = TREE_CAP_CHARS, long_side: int = IMAGE_LONG_SIDE) -> Observation:
    """Build an :class:`Observation` from driver tree text and an optional frame.

    ``screenshot``: ``"always"``, ``"thin"`` (only when the tree has few elements) or ``"never"``.
    """
    tree, ids = compact_tree(raw_tree, cap)
    m = _SELECTOR.search(raw_tree.split("\n", 1)[0])
    obs = Observation(tree=tree, elements=ids, app=app, raw_tree_chars=len(raw_tree), frame=frame,
                      selector=m.group(1) if m else "")
    want = screenshot == "always" or (screenshot == "thin" and obs.thin)
    if want and frame is not None:
        rgb = downscale(frame.pixels, long_side)
        obs.image_png = encode_png(rgb)
        obs.image_size = (rgb.shape[1], rgb.shape[0])
    return obs


class DriverObserver:
    """Observe through the CUA driver (tree) and an optional frame source (pixels).

    ``computer``: the executor's own ``computer_use.Computer`` (``CuaDriver.computer``): element
    numbers are only valid inside the driver session that read them. ``app``: an app name or id for ``computer.app``;
    ``computer.app(int)`` is an index in the desktop list, not a pid. ``frames``: a callable
    returning the newest frame (e.g. ``ScreenStream.latest``) or None. The driver is serial:
    call this only between actions, never while one is running.
    """

    def __init__(self, computer: Any, app: str | int,
                 frames: Callable[[], Any] | None = None, screenshot: str = "always"):
        self.computer, self.app, self.frames, self.screenshot = computer, app, frames, screenshot

    def __call__(self) -> Observation:
        raw = self.computer.app(self.app).read(view="tree").text
        frame = self.frames() if self.frames else None
        return make_observation(raw, frame, app=str(self.app or ""), screenshot=self.screenshot)
