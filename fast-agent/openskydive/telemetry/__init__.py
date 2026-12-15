"""Per-click stage timing.

One click cycle passes through fixed stages in order. ``CycleTimer`` records a
monotonic timestamp per stage, derives the duration between consecutive
stages, and appends one JSON object per cycle to a JSONL file. ``summarize``
reads such a file back and reports count, mean, median, p95 and max per
duration.
"""

from __future__ import annotations

import json
import math
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

STAGES = (
    "frame_captured",
    "frame_received",
    "decision_made",
    "action_sent",
    "action_acked",
)

TOTAL = "total"


def _span(a: str, b: str) -> str:
    return f"{a}->{b}"


# Keys of the durations dict, in a stable order: each consecutive pair, then total.
DURATION_KEYS = tuple(_span(a, b) for a, b in zip(STAGES, STAGES[1:])) + (TOTAL,)


class CycleTimer:
    """Timestamps for one click cycle.

    ``clock`` returns integer nanoseconds and must be monotonic; it defaults to
    ``time.monotonic_ns``. A stage may be marked with an explicit timestamp
    (for example one taken by the capture helper on the same clock).
    """

    def __init__(self, cycle: int | str | None = None, clock: Callable[[], int] = time.monotonic_ns):
        self.cycle = cycle
        self._clock = clock
        self.marks_ns: dict[str, int] = {}

    def mark(self, stage: str, t_ns: int | None = None) -> int:
        if stage not in STAGES:
            raise ValueError(f"unknown stage {stage!r}; expected one of {STAGES}")
        if stage in self.marks_ns:
            raise ValueError(f"stage {stage!r} already marked")
        t = self._clock() if t_ns is None else int(t_ns)
        self.marks_ns[stage] = t
        return t

    def durations_ms(self) -> dict[str, float | None]:
        """Duration between each pair of consecutive stages, in ms.

        A pair with either stage missing is ``None``. ``total`` runs from the
        first to the last stage and is ``None`` unless both were marked.
        """
        m = self.marks_ns
        out: dict[str, float | None] = {}
        for a, b in zip(STAGES, STAGES[1:]):
            out[_span(a, b)] = (m[b] - m[a]) / 1e6 if a in m and b in m else None
        first, last = STAGES[0], STAGES[-1]
        out[TOTAL] = (m[last] - m[first]) / 1e6 if first in m and last in m else None
        return out

    def record(self) -> dict:
        return {
            "cycle": self.cycle,
            "wall_time": datetime.now(timezone.utc).isoformat(),
            "marks_ns": dict(self.marks_ns),
            "missing": [s for s in STAGES if s not in self.marks_ns],
            "durations_ms": self.durations_ms(),
        }

    def append_to(self, path: str | Path) -> dict:
        """Append this cycle as one JSON line to ``path`` and return the record."""
        rec = self.record()
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        return rec


def _p95(xs: list[float]) -> float:
    # Nearest-rank, same definition as the click benchmark page.
    s = sorted(xs)
    return s[math.ceil(0.95 * len(s)) - 1]


def summarize(lines: Iterable[str]) -> dict[str, dict]:
    """Per-duration statistics over JSONL records. Missing (None) values are skipped."""
    values: dict[str, list[float]] = {k: [] for k in DURATION_KEYS}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        for k, v in json.loads(line).get("durations_ms", {}).items():
            if v is not None:
                values.setdefault(k, []).append(float(v))
    out = {}
    for k, xs in values.items():
        if xs:
            out[k] = {
                "count": len(xs),
                "mean": statistics.fmean(xs),
                "median": statistics.median(xs),
                "p95": _p95(xs),
                "max": max(xs),
            }
        else:
            out[k] = {"count": 0, "mean": None, "median": None, "p95": None, "max": None}
    return out


def format_summary(summary: dict[str, dict]) -> str:
    def f(v):
        return "-" if v is None else f"{v:.1f}"

    width = max(len(k) for k in summary)
    rows = [f"{'stage (ms)':<{width}}  {'count':>6} {'mean':>8} {'median':>8} {'p95':>8} {'max':>8}"]
    for k, s in summary.items():
        rows.append(
            f"{k:<{width}}  {s['count']:>6} {f(s['mean']):>8} {f(s['median']):>8} {f(s['p95']):>8} {f(s['max']):>8}"
        )
    return "\n".join(rows)
