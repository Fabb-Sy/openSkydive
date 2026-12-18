"""Clock rows: one run's moments on one time line, read from its run log.

A run log (``bridge/openskydive_bridge/run_log.py``) is one JSONL file per run, each line
``{"event": ..., "t_ms": <since the task came in>, ...}``. This module puts those lines on lanes:

* ``voice``: what was said, and when (``speech`` lines; only the replay bench writes them today);
* ``control``: pause, resume, stop and steer (``signal`` and ``steered`` lines);
* ``model``: each cloud model call (``model_call_started`` / ``model_call_ended``);
* ``tools``: each tool call (``tool_call``, which carries its ``ms``);
* ``look``, ``think``, ``act``: each cycle of watch_and_click's loop (``watch_cycle`` lines);
* ``clicks``: each click the loop sent, at the moment it came back;
* ``screen``: when the screen changed in a way the run must react to (``target`` lines; replay bench only).

A ``watch_cycle`` line is written the moment the cycle after it begins (``watch_area._tell``), so a cycle's
start is the previous cycle's line; the first cycle's start is its line less its last stage.

Draws a text row (any terminal) and an SVG (a browser). Reads only timings and event names: the run log holds no
user content, and neither does a clock row.

    python qa/replay/clock_rows.py <run.jsonl> [--svg out.svg] [--ms-per-char 50]
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

LANES = ("voice", "control", "model", "tools", "look", "think", "act", "clicks", "screen")
CYCLE_EVENT = "watch_cycle"  # jiuwen_local_tools.CYCLE_EVENT; the replay bench writes the same name


@dataclass
class Span:
    start: float
    end: float | None  # None: a moment
    label: str = ""


@dataclass
class Row:
    lanes: dict[str, list[Span]] = field(default_factory=lambda: {lane: [] for lane in LANES})
    end_ms: float = 0.0

    def add(self, lane: str, start: float, end: float | None = None, label: str = "") -> None:
        self.lanes[lane].append(Span(round(start, 1), None if end is None else round(end, 1), label))
        self.end_ms = max(self.end_ms, start if end is None else end)


def load(path: Path) -> list[dict]:
    lines = []
    for text in path.read_text(encoding="utf-8").splitlines():
        text = text.strip()
        if text:
            lines.append(json.loads(text))
    return lines


def row(lines: list[dict]) -> Row:
    """The lanes of one run's lines (see the module's docstring)."""
    out = Row()
    model_started: dict[int, float] = {}
    previous_cycle_at: float | None = None
    for line in lines:
        event, t = line.get("event"), float(line.get("t_ms", 0.0))
        out.end_ms = max(out.end_ms, t)
        if event == "speech":
            out.add("voice", float(line["start_ms"]), float(line["end_ms"]), line.get("source", ""))
        elif event == "signal":
            out.add("control", t, None, str(line.get("action", "")))
        elif event == "steered":
            out.add("control", t, None, "steer")
        elif event == "model_call_started":
            model_started[int(line.get("n", 0))] = t
        elif event == "model_call_ended":
            n = int(line.get("n", 0))
            start = model_started.pop(n, t - float(line.get("ms", 0.0)))
            out.add("model", start, t, f"#{n}")
        elif event == "tool_call":
            out.add("tools", t - float(line.get("ms", 0.0)), t, str(line.get("name", "")))
        elif event == "target":
            out.add("screen", t, None, "new target")
        elif event == CYCLE_EVENT:
            at = {k: float(v) for k, v in (line.get("at") or {}).items()}
            begun = previous_cycle_at if previous_cycle_at is not None else t - max(at.values(), default=0.0)
            previous_cycle_at = t
            _cycle(out, begun, at, line)
        elif event in ("watch_and_click", "run_ended"):
            previous_cycle_at = None  # the next cycle line, if any, starts another loop
    return out


def _cycle(out: Row, begun: float, at: dict[str, float], line: dict) -> None:
    n = line.get("n", "")
    if "looked" in at:
        out.add("look", begun, begun + at["looked"], f"#{n}")
    if "model" in at:
        out.add("think", begun + at.get("checked", at.get("looked", 0.0)), begun + at["model"], f"#{n}")
    if "clicked" in at:
        out.add("act", begun + at.get("matched", at["model"]), begun + at["clicked"], f"#{n}")
        out.add("clicks", begun + at["clicked"], None, f"#{n}")
    elif "sent" in at:
        out.add("act", begun + at.get("matched", at["sent"]), begun + at["sent"], f"#{n} sent")


def text(r: Row, ms_per_char: float = 50.0, width: int | None = None) -> str:
    """The row as text: one line per lane that has anything, ``█`` for a span, ``|`` for a moment."""
    columns = width or max(10, int(r.end_ms / ms_per_char) + 2)
    scale = ms_per_char if width is None else max(r.end_ms, 1.0) / (columns - 1)
    lines = [f"{'':8}0 ms{' ' * max(0, columns - 4 - len(f'{r.end_ms:.0f} ms'))}{r.end_ms:.0f} ms"]
    for lane in LANES:
        spans = r.lanes[lane]
        if not spans:
            continue
        cells = [" "] * columns
        for span in spans:
            first = min(columns - 1, int(span.start / scale))
            if span.end is None:
                cells[first] = "|"
                continue
            last = min(columns - 1, max(first, int(span.end / scale)))
            for i in range(first, last + 1):
                if cells[i] != "|":
                    cells[i] = "█"
        lines.append(f"{lane:<8}" + "".join(cells).rstrip())
    lines.append(f"{'':8}one character = {scale:.0f} ms")
    return "\n".join(lines)


COLOURS = {"voice": "#1d5fc2", "control": "#a8531a", "model": "#6b4fa0", "tools": "#5a6675", "look": "#18775a",
           "think": "#3c9d7a", "act": "#0f5a44", "clicks": "#0f5a44", "screen": "#b23a3a"}


def svg(r: Row, title: str = "", px_per_s: float = 120.0) -> str:
    """The row as an SVG: one band per lane, a tick every second."""
    left, lane_h, top = 70, 22, 28
    used = [lane for lane in LANES if r.lanes[lane]]
    width = left + int(r.end_ms / 1000 * px_per_s) + 20
    height = top + lane_h * len(used) + 24
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'font-family="sans-serif" font-size="11">',
             f'<text x="4" y="14" font-weight="600">{escape(title)}</text>']
    for second in range(int(r.end_ms // 1000) + 1):
        x = left + second * px_per_s
        parts.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{height - 18}" stroke="#d3d9e0"/>')
        parts.append(f'<text x="{x:.1f}" y="{height - 6}" text-anchor="middle" fill="#5a6675">{second} s</text>')
    for i, lane in enumerate(used):
        y = top + i * lane_h
        parts.append(f'<text x="4" y="{y + 14}">{lane}</text>')
        colour = COLOURS[lane]
        for span in r.lanes[lane]:
            x = left + span.start / 1000 * px_per_s
            tip = escape(f"{span.label} {span.start:.1f}" + ("" if span.end is None else f"–{span.end:.1f}") + " ms")
            if span.end is None:
                parts.append(f'<line x1="{x:.1f}" y1="{y + 3}" x2="{x:.1f}" y2="{y + lane_h - 3}" stroke="{colour}" '
                             f'stroke-width="2"><title>{tip}</title></line>')
            else:
                w = max(1.0, (span.end - span.start) / 1000 * px_per_s)
                parts.append(f'<rect x="{x:.1f}" y="{y + 5}" width="{w:.1f}" height="{lane_h - 10}" fill="{colour}" '
                             f'opacity="0.75"><title>{tip}</title></rect>')
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_log", type=Path)
    parser.add_argument("--svg", type=Path, help="also write the row as an SVG here")
    parser.add_argument("--ms-per-char", type=float, default=50.0)
    args = parser.parse_args()
    r = row(load(args.run_log))
    print(text(r, args.ms_per_char))
    if args.svg:
        args.svg.write_text(svg(r, args.run_log.name), encoding="utf-8")


if __name__ == "__main__":
    main()
