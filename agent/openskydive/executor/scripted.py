"""TEST TOOL ONLY: a scripted proposer that feeds fixed screen positions at a fixed rate.

It exercises the executor and the driver without any model. It never looks at the screen:
positions come from the caller. Each position is wrapped in a synthetic 2x "frame" covering
the allowed region, so the executor's pixel-to-point conversion runs as it does for a real
engine. Not for use by any engine.
"""

from __future__ import annotations

import time
from typing import Iterable

from openskydive.streams.screen import point_to_pixel

from .core import Executor, Proposal

SCALE = (2.0, 2.0)


def proposal_at(x: float, y: float, region, epoch: int, seq: int, confidence: float = 1.0) -> Proposal:
    """A proposal whose pixel maps back to (about) screen point (x, y) in a 2x frame of ``region``."""
    px, py = point_to_pixel(x, y, region, SCALE)
    return Proposal(px, py, confidence, seq, epoch, tuple(region), SCALE)


def run_script(
    executor: Executor,
    points: Iterable[tuple[float, float]],
    gap_s: float,
    frame_region=None,
    confidence: float = 1.0,
) -> list[str]:
    """Propose each point, ``gap_s`` after the previous click was acknowledged (0 = at once),
    until the list ends or the executor stops. Returns the verdicts."""
    region = frame_region or executor.rules.region
    verdicts = []
    for seq, (x, y) in enumerate(points):
        if not executor.running:
            break
        before = executor.clicks_sent
        verdicts.append(executor.propose(proposal_at(x, y, region, executor.epoch, seq, confidence)))
        if verdicts[-1] != "pending":
            continue
        # Wait for this click to finish so every proposal becomes one click; then the gap.
        while executor.running and executor.clicks_sent == before:
            time.sleep(0.0005)
        if gap_s > 0:
            time.sleep(gap_s)
    return verdicts
