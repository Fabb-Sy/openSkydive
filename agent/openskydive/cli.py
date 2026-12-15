"""Command-line entry point: ``openskydive``."""

from __future__ import annotations

import argparse
import functools
import json
import re
import sys
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

from openskydive import telemetry
from openskydive.loop.engines import default_engine

# The benchmark lives in the repository, next to the package (editable / source checkout).
CLICK_DIR = Path(__file__).resolve().parent.parent / "benchmarks" / "click"
CLICK_PAGE = "click_benchmark.html"


# ---- bench click -----------------------------------------------------------

def click_query(args: argparse.Namespace) -> dict[str, str]:
    """Map CLI options onto the page's URL parameters; omitted options use the page defaults."""
    q = {}
    for opt, param in (("grid", "grid"), ("size", "size"), ("duration", "duration"), ("seed", "seed"), ("label", "label")):
        v = getattr(args, opt)
        if v is not None:
            q[param] = str(v)
    return q


def click_url(host: str, port: int, query: dict[str, str]) -> str:
    url = f"http://{host}:{port}/{CLICK_PAGE}"
    return f"{url}?{urlencode(query)}" if query else url


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - signature from base class
        pass


def cmd_bench_click(args: argparse.Namespace) -> int:
    if not (CLICK_DIR / CLICK_PAGE).is_file():
        print(f"benchmark page not found at {CLICK_DIR / CLICK_PAGE} (run from a source checkout)", file=sys.stderr)
        return 1
    # Static files only: nothing here exposes the target position.
    handler = functools.partial(_QuietHandler, directory=str(CLICK_DIR))
    try:
        server = ThreadingHTTPServer((args.host, args.port), handler)
    except OSError as e:
        print(f"cannot listen on {args.host}:{args.port}: {e.strerror}; try --port 0 for a free port", file=sys.stderr)
        return 1
    url = click_url(args.host, server.server_address[1], click_query(args))
    print(f"Serving {CLICK_DIR}")
    print(f"Open: {url}", flush=True)
    print("Ctrl-C to stop. Save a result with: pbpaste | openskydive bench record", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


# ---- bench record ----------------------------------------------------------

_NUM = (int, float)
_SHAPE = {
    "benchmark": str,
    "version": int,
    "correct": int,
    "misses": int,
    "rejected_untrusted": int,
    "accuracy_pct": _NUM + (type(None),),
    "clicks_per_min": _NUM,
    "reaction_ms": dict,
    "early_hits": int,
    "started_by": (str, type(None)),
    "params": dict,
    "finished_at": str,
}
_REACTION_KEYS = ("n", "mean", "median", "p95", "max", "min")
_PARAM_KEYS = ("grid", "size_px", "duration_s", "seed", "label", "device_pixel_ratio")


def validate_click_result(r: object) -> list[str]:
    """Return a list of problems; empty means the object has the page's result shape."""
    if not isinstance(r, dict):
        return ["result must be a JSON object"]
    errs = []
    for k, t in _SHAPE.items():
        if k not in r:
            errs.append(f"missing key {k!r}")
        elif not isinstance(r[k], t) or isinstance(r[k], bool):
            errs.append(f"key {k!r} has wrong type {type(r[k]).__name__}")
    if r.get("benchmark") != "openskydive-click":
        errs.append("benchmark must be 'openskydive-click'")
    if r.get("version") != 1:
        errs.append("unsupported version (expected 1)")
    if isinstance(r.get("reaction_ms"), dict):
        errs += [f"reaction_ms missing {k!r}" for k in _REACTION_KEYS if k not in r["reaction_ms"]]
    if isinstance(r.get("params"), dict):
        errs += [f"params missing {k!r}" for k in _PARAM_KEYS if k not in r["params"]]
    return errs


def result_filename(r: dict, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", str(r.get("params", {}).get("label", ""))).strip("-")
    return f"{stamp}_{label}.json" if label else f"{stamp}.json"


def cmd_bench_record(args: argparse.Namespace) -> int:
    text = sys.stdin.read() if args.json in (None, "-") else args.json
    try:
        r = json.loads(text)
    except json.JSONDecodeError as e:
        print(f"not valid JSON: {e}", file=sys.stderr)
        return 2
    errs = validate_click_result(r)
    if errs:
        print("not a click benchmark result:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 2
    out_dir = Path(args.out) if args.out else CLICK_DIR / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / result_filename(r)
    if path.exists():
        print(f"{path} already exists", file=sys.stderr)
        return 1
    path.write_text(json.dumps(r, indent=2) + "\n", encoding="utf-8")
    print(path)
    return 0


# ---- telemetry -------------------------------------------------------------

def cmd_telemetry_summary(args: argparse.Namespace) -> int:
    with open(args.file, encoding="utf-8") as f:
        print(telemetry.format_summary(telemetry.summarize(f)))
    return 0


# ---- executor dry-run ------------------------------------------------------

def _floats(text: str, n: int) -> tuple[float, ...]:
    v = tuple(float(x) for x in text.split(","))
    if len(v) != n:
        raise argparse.ArgumentTypeError(f"expected {n} comma-separated numbers, got {text!r}")
    return v


class _DryRunDriver:
    """Stands in for the desktop driver: sleeps like a click and prints it. Clicks nothing."""

    def __init__(self, click_s: float):
        self.click_s = click_s

    def click(self, x: float, y: float) -> None:
        import time

        time.sleep(self.click_s)
        print(f"  click ({x:.1f}, {y:.1f})", flush=True)


def cmd_executor_dry_run(args: argparse.Namespace) -> int:
    from openskydive.executor import Executor, Rules
    from openskydive.executor.scripted import run_script

    region = _floats(args.region, 4)
    if args.points:
        points = [_floats(p, 2) for p in args.points.split(";")]
    else:  # a fixed walk over the region's interior
        x, y, w, h = region
        points = [(x + w * (0.1 + 0.8 * ((i * 7) % 10) / 9), y + h * (0.1 + 0.8 * ((i * 3) % 10) / 9)) for i in range(args.count)]
    rules = Rules(region=region, time_limit_s=args.time_limit, max_rate_hz=args.max_rate, min_confidence=args.min_confidence)
    ex = Executor(_DryRunDriver(args.click_ms / 1000), rules, telemetry_path=args.telemetry).start()
    print(f"dry run (no real clicks): {len(points)} scripted proposals, gap {args.gap_ms} ms, rules {rules}")
    run_script(ex, points, args.gap_ms / 1000, confidence=args.confidence)
    ex.stop("script_finished")
    report = ex.wait()
    print(json.dumps(report.to_dict(), indent=2))
    if args.telemetry:
        with open(args.telemetry, encoding="utf-8") as f:
            print(telemetry.format_summary(telemetry.summarize(f)))
    return 0


# ---- run click -------------------------------------------------------------

def _opts(pairs: list[str] | None) -> dict:
    out = {}
    for kv in pairs or []:
        k, _, v = kv.partition("=")
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def cmd_run_click(args: argparse.Namespace) -> int:
    from openskydive.loop.click_run import run_click
    from openskydive.loop.engines import load_engine

    engine = load_engine(args.engine, _opts(args.opt))
    if args.label is None:
        args.label = f"{args.engine}"
    return run_click(args, engine)


def cmd_run_task(args: argparse.Namespace) -> int:
    from openskydive.loop.task_run import run_task_cli

    return run_task_cli(args)


def cmd_setup_ax_reader(args: argparse.Namespace) -> int:
    from openskydive.setup_ax import main as build

    return build()


# ---- parser ----------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="openskydive")
    sub = p.add_subparsers(dest="command", required=True)

    bench = sub.add_parser("bench", help="benchmarks").add_subparsers(dest="bench", required=True)

    c = bench.add_parser("click", help="serve the click benchmark page on a local port")
    c.add_argument("--grid", type=int, help="cells per side (page: 2-64, default 16)")
    c.add_argument("--size", type=int, help="grid side in CSS px (page: 160-4000, default 640)")
    c.add_argument("--duration", type=int, help="run length in seconds (page: 1-3600, default 60)")
    c.add_argument("--seed", type=int, help="uint32 seed for the target sequence (page default: random)")
    c.add_argument("--label", help="heading shown above the grid")
    c.add_argument("--host", default="127.0.0.1")
    c.add_argument("--port", type=int, default=8765, help="0 picks a free port")
    c.set_defaults(func=cmd_bench_click)

    r = bench.add_parser("record", help="validate a result JSON and save it under benchmarks/click/results/")
    r.add_argument("json", nargs="?", help="result JSON text; omit or '-' to read stdin")
    r.add_argument("--out", help="output directory (default: benchmarks/click/results)")
    r.set_defaults(func=cmd_bench_record)

    tel = sub.add_parser("telemetry", help="stage timing").add_subparsers(dest="telemetry", required=True)
    s = tel.add_parser("summary", help="count/mean/median/p95/max per stage from a JSONL file")
    s.add_argument("file")
    s.set_defaults(func=cmd_telemetry_summary)

    exe = sub.add_parser("executor", help="the click executor").add_subparsers(dest="executor", required=True)
    d = exe.add_parser("dry-run", help="run the executor with the scripted test proposer and a fake driver")
    d.add_argument("--region", default="100,100,400,300", help="allowed region x,y,w,h in screen points")
    d.add_argument("--points", help="'x,y;x,y;...' screen points to propose (default: a fixed walk in the region)")
    d.add_argument("--count", type=int, default=10, help="number of default points")
    d.add_argument("--gap-ms", type=float, default=0, help="pause after each click before the next proposal")
    d.add_argument("--click-ms", type=float, default=100, help="simulated driver time per click")
    d.add_argument("--time-limit", type=float, default=60, help="hard run limit in seconds")
    d.add_argument("--max-rate", type=float, default=10, help="maximum clicks per second")
    d.add_argument("--min-confidence", type=float, default=0.5)
    d.add_argument("--confidence", type=float, default=1.0, help="confidence the scripted proposer reports")
    d.add_argument("--telemetry", help="append per-click stage timing to this JSONL file")
    d.set_defaults(func=cmd_executor_dry_run)

    run = sub.add_parser("run", help="model-decided runs").add_subparsers(dest="run", required=True)
    rc = run.add_parser("click", help="a model-decided run on the click benchmark page (real clicks in its window)")
    rc.add_argument("--engine", required=True, help="click engine name (openskydive.loop.engines)")
    rc.add_argument("--opt", action="append", help="engine option key=value (repeatable)")
    rc.add_argument("--instruction", default="click the blue square")
    rc.add_argument("--grid", type=int)
    rc.add_argument("--size", type=int)
    rc.add_argument("--duration", type=int)
    rc.add_argument("--seed", type=int)
    rc.add_argument("--label", help="page label; default: the engine name")
    rc.add_argument("--min-confidence", type=float, default=0.0)
    rc.add_argument("--max-rate", type=float, default=10.0, help="maximum clicks per second")
    rc.add_argument("--start-timeout", type=float, default=20.0, help="seconds allowed before the model starts the page")
    rc.add_argument("--settle-ms", type=float, default=45.0)
    rc.add_argument("--retry-ms", type=float, default=1000.0)
    rc.add_argument("--crop", choices=["full", "union", "components"], default="full",
                    help="what the engine sees: the whole canvas, or crops around what changed since the last decision")
    rc.add_argument("--crop-min-side", type=int, default=224)
    rc.add_argument("--crop-margin", type=int, default=32)
    rc.add_argument("--crop-min-confidence", type=float, default=0.0)
    rc.add_argument("--gate-step", type=int, default=4)
    rc.add_argument("--gate-threshold", type=int, default=0)
    rc.add_argument("--save-frames", type=int, default=0, help="keep the first N decided frames as PNG (marked answer)")
    rc.add_argument("--dry-run", action="store_true", help="fake driver: no clicks, nothing recorded")
    rc.add_argument("--out", help="results directory (default: benchmarks/click/results)")
    rc.add_argument("-v", "--verbose", action="store_true", help="print every cycle")
    rc.set_defaults(func=cmd_run_click)

    rt = run.add_parser("task", help="carry out a task sentence on screen (planner + fast engine + executor)")
    rt.add_argument("task", help='the task, e.g. "compute 12 times 7"')
    where = rt.add_mutually_exclusive_group()
    where.add_argument("--app", help="the one app the run may act in (opened/activated first); default: the frontmost app")
    where.add_argument("--url", help="open this page in a dedicated browser window and act only there")
    where.add_argument("--dry-page", action="store_true", help="the planner's local test page in a dedicated window")
    rt.add_argument("--model", default="claude-sonnet-5-5", help="planner model")
    rt.add_argument("--effort", default="low")
    rt.add_argument("--engine", default=default_engine(), help="fast engine for visual targets (default: gui-actor-mlx on Apple silicon, else gui-actor)")
    rt.add_argument("--engine-side", type=int, default=448)
    rt.add_argument("--min-confidence", type=float, default=None,
                    help="engine answers below this are 'not found' (default: plan 0.10, measured; step 0)")
    rt.add_argument("--max-steps", type=int, default=15)
    rt.add_argument("--mode", choices=("plan", "step"), default="plan",
                    help="plan (default): the planner gives a short plan that the stream-driven runner carries "
                         "out, returning to the planner only on events; step: one planner call per action "
                         "(for comparison)")
    rt.add_argument("--max-plans", type=int, default=8, help="plan mode: planner calls at most")
    rt.add_argument("--time-limit", type=float, default=180.0, help="seconds")
    rt.add_argument("--out", default="task-runs", help="directory for transcripts")
    rt.add_argument("--element-clicks", action="store_true",
                    help="click elements through the driver's element action only (slower); default: at the "
                         "element's centre as a point click when that is safe")
    rt.set_defaults(func=cmd_run_task)

    st = sub.add_parser("setup", help="one-time setup").add_subparsers(dest="setup", required=True)
    ax = st.add_parser("ax-reader", help="build the driver's accessibility-tree reader once (needs Rust 1.85.1)")
    ax.set_defaults(func=cmd_setup_ax_reader)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
