"""Engine names for ``openskydive run``. Only real models are listed here; the test-only scripted
engine lives under ``tests/`` and cannot be selected."""

from __future__ import annotations

import importlib
import importlib.util
import platform
import sys


def _make(module: str, cls: str):
    def build(**opts):
        return getattr(importlib.import_module(module), cls)(**opts)
    return build


ENGINES = {
    "gui-actor": _make("openskydive.engines.loop_candidates", "GuiActorEngine"),
    "gui-actor-mlx": _make("openskydive.engines.gui_actor_mlx", "GuiActorMLX"),  # Apple silicon only
    "gui-decisions": _make("openskydive.engines.gui_decisions", "GuiDecisionsEngine"),
}


def default_engine() -> str:
    """GUI-Actor on MLX on Apple silicon (live 16x16: 147 correct / 98.7% / 396 ms mean reaction against
    PyTorch's 117 / 99.2% / 500 ms), PyTorch everywhere else."""
    apple = sys.platform == "darwin" and platform.machine() == "arm64"
    return "gui-actor-mlx" if apple and importlib.util.find_spec("mlx_vlm") else "gui-actor"


def load_engine(name: str, opts: dict | None = None):
    if name not in ENGINES:
        raise SystemExit(f"unknown engine {name!r}; choose from {sorted(ENGINES)}")
    engine = ENGINES[name](**(opts or {}))
    engine.options = dict(opts or {})
    if getattr(engine, "test_only", False):
        raise SystemExit(f"{name} is a test-only engine")
    return engine
