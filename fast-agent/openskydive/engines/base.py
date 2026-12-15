"""The click engine interface: a frame and an instruction in, one pixel position out.

An engine is a model that looks at the pixels and decides where to click. It must not use
colour thresholds or other hand-written detectors to make that decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import numpy as np


@dataclass(frozen=True)
class Point:
    """Where to click, in frame pixels (continuous: pixel ``i`` spans ``[i, i + 1)``).

    ``confidence`` is the engine's own score in [0, 1]; it is not calibrated and not comparable
    across engines. Map to screen points with ``Frame.to_point(x - 0.5, y - 0.5)`` or
    :func:`openskydive.streams.pixel_to_point`.
    """

    x: float
    y: float
    confidence: float


@runtime_checkable
class ClickEngine(Protocol):
    name: str

    def locate(self, pixels: np.ndarray, instruction: str) -> Point:
        """``pixels``: ``(height, width, 4)`` uint8 BGRA, as in ``Frame.pixels``."""
        ...


def bgra_to_rgb(pixels: np.ndarray) -> np.ndarray:
    """A contiguous ``(h, w, 3)`` RGB copy of a BGRA (or BGR) frame."""
    if pixels.ndim != 3 or pixels.shape[2] not in (3, 4) or pixels.dtype != np.uint8:
        raise ValueError(f"expected (h, w, 3|4) uint8 BGRA pixels, got {pixels.shape} {pixels.dtype}")
    return np.ascontiguousarray(pixels[..., 2::-1])


def fit_size(width: int, height: int, max_side: int, multiple: int) -> tuple[int, int]:
    """Model input size: the longer side at most ``max_side``, both sides multiples of ``multiple``."""
    s = min(1.0, max_side / max(width, height))
    return (max(multiple, round(width * s / multiple) * multiple),
            max(multiple, round(height * s / multiple) * multiple))


def unit_to_frame(u: float, v: float, width: int, height: int) -> tuple[float, float]:
    """A position in [0, 1] of the model's input image to frame pixels (the input is a uniform resize)."""
    return (min(max(u, 0.0), 1.0) * width, min(max(v, 0.0), 1.0) * height)
