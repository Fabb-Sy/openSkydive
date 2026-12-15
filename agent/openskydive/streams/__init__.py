"""Input streams for openSkydive (screen capture)."""

from .gate import Change, ChangeGate, detect_change
from .screen import (
    Frame,
    ScreenCaptureError,
    ScreenRecordingPermissionError,
    ScreenStream,
    list_displays,
    now_ns,
    pixel_to_point,
    point_to_pixel,
)

__all__ = [
    "Change", "ChangeGate", "detect_change", "Frame", "ScreenCaptureError",
    "ScreenRecordingPermissionError", "ScreenStream", "list_displays", "now_ns",
    "pixel_to_point", "point_to_pixel",
]
