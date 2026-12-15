import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from openskydive import cli

SAMPLE = {
    "benchmark": "openskydive-click",
    "version": 1,
    "correct": 3,
    "misses": 0,
    "rejected_untrusted": 0,
    "accuracy_pct": 100,
    "clicks_per_min": 36,
    "reaction_ms": {"n": 3, "mean": 410.2, "median": 400.1, "p95": 450.3, "max": 450.3, "min": 380.2},
    "early_hits": 0,
    "started_by": "button",
    "params": {"device_pixel_ratio": 2, "grid": 16, "size_px": 640, "duration_s": 5, "seed": 1, "label": "smoke test"},
    "finished_at": "2026-12-15T06:00:00.000Z",
}


def parse(*argv):
    return cli.build_parser().parse_args(list(argv))


def test_click_defaults_leave_page_defaults():
    a = parse("bench", "click")
    assert cli.click_query(a) == {}
    assert (a.host, a.port) == ("127.0.0.1", 8765)
    assert cli.click_url(a.host, a.port, {}) == "http://127.0.0.1:8765/click_benchmark.html"


def test_click_options_map_to_url_parameters():
    a = parse("bench", "click", "--grid", "8", "--size", "800", "--duration", "10", "--seed", "42", "--label", "fast engine")
    q = cli.click_query(a)
    assert q == {"grid": "8", "size": "800", "duration": "10", "seed": "42", "label": "fast engine"}
    assert cli.click_url("127.0.0.1", 9000, q) == (
        "http://127.0.0.1:9000/click_benchmark.html?grid=8&size=800&duration=10&seed=42&label=fast+engine"
    )


def test_click_page_present():
    assert (cli.CLICK_DIR / cli.CLICK_PAGE).is_file()


def test_validate_accepts_page_shape():
    assert cli.validate_click_result(SAMPLE) == []


def test_validate_accepts_no_clicks():
    r = dict(SAMPLE, correct=0, accuracy_pct=None, clicks_per_min=0,
             reaction_ms={k: None for k in SAMPLE["reaction_ms"]} | {"n": 0})
    assert cli.validate_click_result(r) == []


@pytest.mark.parametrize(
    "bad, msg",
    [
        ([], "JSON object"),
        ({k: v for k, v in SAMPLE.items() if k != "correct"}, "missing key 'correct'"),
        (dict(SAMPLE, benchmark="other"), "benchmark must be"),
        (dict(SAMPLE, correct="3"), "wrong type"),
        (dict(SAMPLE, params={"grid": 16}), "params missing"),
    ],
)
def test_validate_rejects(bad, msg):
    assert any(msg in e for e in cli.validate_click_result(bad))


def test_result_filename():
    now = datetime(2026, 12, 15, 6, 7, 8, tzinfo=timezone.utc)
    assert cli.result_filename(SAMPLE, now) == "20261215T060708Z_smoke-test.json"
    assert cli.result_filename(dict(SAMPLE, params=dict(SAMPLE["params"], label="")), now) == "20261215T060708Z.json"


def test_record_from_arg_and_stdin(tmp_path, monkeypatch, capsys):
    assert cli.main(["bench", "record", json.dumps(SAMPLE), "--out", str(tmp_path / "a")]) == 0
    saved = Path(capsys.readouterr().out.strip())
    assert json.loads(saved.read_text()) == SAMPLE

    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(SAMPLE)))
    assert cli.main(["bench", "record", "--out", str(tmp_path / "b")]) == 0
    assert len(list((tmp_path / "b").iterdir())) == 1


def test_record_rejects_bad_input(tmp_path, capsys):
    assert cli.main(["bench", "record", "{nope", "--out", str(tmp_path)]) == 2
    assert cli.main(["bench", "record", "{}", "--out", str(tmp_path)]) == 2
    assert list(tmp_path.iterdir()) == []


def test_telemetry_summary_command(tmp_path, capsys):
    from openskydive.telemetry import CycleTimer, STAGES
    p = tmp_path / "c.jsonl"
    t = CycleTimer()
    for i, s in enumerate(STAGES):
        t.mark(s, i * 1_000_000)
    t.append_to(p)
    assert cli.main(["telemetry", "summary", str(p)]) == 0
    assert "total" in capsys.readouterr().out


def test_page_logic_with_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not found on PATH: benchmarks/click/check_logic.mjs (page statistics) not run")
    r = subprocess.run([node, str(cli.CLICK_DIR / "check_logic.mjs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
