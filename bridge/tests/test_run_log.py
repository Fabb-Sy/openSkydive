"""The run log: one JSONL file per run, the latest few kept, timings and lengths only."""

import json
import os
from pathlib import Path

from openskydive_bridge.plan_runner import PlanRun
from openskydive_bridge.run_log import RunLog, folder

from .test_plan_runner import Calculator, instant


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_the_folder_is_beside_the_apps_file_unless_named_or_off(tmp_path):
    home = Path("/home/someone")
    assert folder({}, "darwin", home) == \
        home / "Library" / "Application Support" / "dev.thinkflowlab.openskydive" / "runs"
    assert folder({"XDG_DATA_HOME": "/data"}, "linux", home) == Path("/data/dev.thinkflowlab.openskydive/runs")
    assert folder({"OPENSKYDIVE_RUN_LOGS": str(tmp_path)}, "darwin", home) == tmp_path
    for off in ("off", "OFF", "0", "no"):
        assert folder({"OPENSKYDIVE_RUN_LOGS": off}, "darwin", home) is None


def test_each_mark_is_one_line_timed_from_the_start(tmp_path):
    clock = Clock()
    log = RunLog.start(tmp_path, clock=clock)
    log.mark("task_received", query_len=12)
    clock.now += 0.25
    log.mark("agent_built", ms=250.0)
    assert lines(log.path) == [{"event": "task_received", "t_ms": 0.0, "query_len": 12},
                               {"event": "agent_built", "t_ms": 250.0, "ms": 250.0}]


def test_only_the_latest_runs_are_kept(tmp_path):
    for n in range(5):
        old = tmp_path / f"20261201-10000{n}-42-00000{n}.jsonl"
        old.write_text("{}\n")
        os.utime(old, (1000 + n, 1000 + n))
    (tmp_path / "notes.txt").write_text("not a run")
    log = RunLog.start(tmp_path, keep=3)
    kept = sorted(path.name for path in tmp_path.glob("*.jsonl"))
    assert kept == sorted(["20261201-100003-42-000003.jsonl", "20261201-100004-42-000004.jsonl", log.path.name])
    assert (tmp_path / "notes.txt").exists()


def test_other_jsonl_files_in_the_folder_are_never_removed(tmp_path):
    """(review 1, item 12) OPENSKYDIVE_RUN_LOGS may name a folder that holds other files."""
    for n in range(5):
        other = tmp_path / f"data-{n}.jsonl"
        other.write_text("{}\n")
        os.utime(other, (1000 + n, 1000 + n))
    RunLog.start(tmp_path, keep=2)
    assert all((tmp_path / f"data-{n}.jsonl").exists() for n in range(5))


def test_a_folder_that_cannot_be_written_logs_nothing_and_fails_nothing(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    log = RunLog.start(blocker / "runs")
    assert log.path is None
    log.mark("task_received")  # no error
    off = RunLog.start(None)
    off.mark("task_received")
    assert off.path is None


async def test_a_plan_records_typed_text_by_its_length_only():
    secret = "my secret words"
    step = {"kind": "type", "title": "Type the note", "text": secret, "expect": {"kind": "none"}}
    outcome = await PlanRun(Calculator(), sleep=instant)({"app": "Calculator", "steps": [step]})
    assert outcome.records[0]["text_len"] == len(secret)
    assert secret not in json.dumps(outcome.records) and secret not in json.dumps(outcome.before)
