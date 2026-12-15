"""Click engines: models that decide a click position from screen pixels.

Implementations import their runtime (MLX, PyTorch) lazily; install them with ``--extra models``.
"""

from .base import ClickEngine, Point, bgra_to_rgb, fit_size, unit_to_frame

__all__ = ["ClickEngine", "Point", "bgra_to_rgb", "fit_size", "unit_to_frame"]
