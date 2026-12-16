import json
import queue
import subprocess
import sys
import threading
from pathlib import Path

FIXTURES = (Path(__file__).parents[2] / "protocol" / "fixtures.jsonl").read_text().splitlines()
START = next(line for line in FIXTURES if '"type":"start"' in line)


def test_the_fake_bridge_runs_a_task_from_start_to_done():
    bridge = subprocess.Popen(
        [sys.executable, "-m", "openskydive_bridge", "--fake", "--step-delay", "0"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        bridge.stdin.write(START + "\n")
        bridge.stdin.flush()
        events = []
        while not events or events[-1]["type"] != "done":
            line = bridge.stdout.readline()
            assert line, "the bridge closed its output before finishing"
            events.append(json.loads(line))
        bridge.stdin.close()
        assert bridge.wait(timeout=5) == 0
    finally:
        bridge.kill()
        bridge.stdout.close()
        bridge.stderr.close()
    assert all(event["dir"] == "event" and event["task"] == "t1" for event in events)
    assert events[0]["type"] == "thinking"
    assert [event["n"] for event in events if event["type"] == "step"] == [1, 2, 3, 4]
    assert events[-1]["steps"] == 4


def _command(kind, **fields):
    return json.dumps({"dir": "command", "type": kind, "task": "t1", **fields}) + "\n"


def test_the_fake_bridge_runs_a_driven_step_and_answers_it_apart_from_the_events():
    bridge = subprocess.Popen(
        [sys.executable, "-m", "openskydive_bridge", "--fake", "--step-delay", "0"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        bridge.stdin.write(_command("drive", text="Export the report", mode="act"))
        bridge.stdin.write(_command("step", id="s1", title="Look at Numbers", code="computer.app('Numbers').read()"))
        bridge.stdin.write(_command("finish", summary="Exported it"))
        bridge.stdin.flush()
        lines = []
        while not lines or lines[-1].get("type") != "done":
            line = bridge.stdout.readline()
            assert line, "the bridge closed its output before finishing"
            lines.append(json.loads(line))
        bridge.stdin.close()
        assert bridge.wait(timeout=5) == 0
    finally:
        bridge.kill()
        bridge.stdout.close()
        bridge.stderr.close()
    replies = [line for line in lines if line["dir"] == "reply"]
    assert [(r["type"], r["id"], r["outcome"]) for r in replies] == [("step_result", "s1", "ran")]
    assert "nothing was clicked" in replies[0]["content"][0]["text"]
    events = [line for line in lines if line["dir"] == "event"]
    assert [e["type"] for e in events] == ["thinking", "step", "thinking", "done"]
    assert events[-1]["summary"] == "Exported it"


def test_a_driven_step_is_answered_while_the_drive_is_still_open():
    """The calling agent waits for this reply before it sends anything else, so it must not sit in a buffer."""
    bridge = subprocess.Popen(
        [sys.executable, "-m", "openskydive_bridge", "--fake", "--step-delay", "0"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    lines: queue.Queue[str] = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line) for line in bridge.stdout], daemon=True).start()
    try:
        bridge.stdin.write(_command("drive", text="Export the report", mode="act"))
        bridge.stdin.write(_command("step", id="s1", title="Look at Numbers", code="computer.app('Numbers').read()"))
        bridge.stdin.flush()
        reply = {"dir": None}
        while reply["dir"] != "reply":
            reply = json.loads(lines.get(timeout=10))
    finally:
        bridge.kill()
        bridge.wait(timeout=5)
    assert (reply["type"], reply["id"]) == ("step_result", "s1")
