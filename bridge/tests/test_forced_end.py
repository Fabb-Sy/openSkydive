"""The app ended by force while the agent asks for a confirmation (#189): the real bridge process must end on its own
within a few seconds, and its agent must make no model call and no input after the app is gone.

Ending the app by force closes its ends of the bridge's pipes, and nothing else reaches the bridge; the test closes
the same two ends itself, so it runs alike on macOS, Linux and Windows without killing a process of its own.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from openskydive_bridge.server import CLOSE_SECONDS

HERE = Path(__file__).parent
FIXTURES = (HERE.parents[1] / "protocol" / "fixtures.jsonl").read_text(encoding="utf-8").splitlines()
START = next(line for line in FIXTURES if '"type":"start"' in line)
# The bridge's own limit, and time for Python to start and to end.
ENDS_WITHIN = CLOSE_SECONDS + 4


def _calls(path: Path) -> list[tuple[str, float]]:
    if not path.exists():
        return []
    return [(kind, float(at)) for kind, at in (line.split() for line in path.read_text(encoding="utf-8").splitlines())]


def test_the_bridge_ends_and_calls_nothing_more_when_the_app_is_ended_during_a_confirmation(tmp_path):
    calls, log = tmp_path / "calls.txt", tmp_path / "bridge.log"
    with open(log, "wb") as stderr:
        bridge = subprocess.Popen(
            [sys.executable, str(HERE / "forced_end_bridge.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
            env={**_environment(), "FORCED_END_CALLS": str(calls)},
        )
    try:
        bridge.stdin.write((START + "\n").encode())
        bridge.stdin.flush()
        events = []
        while not events or events[-1]["type"] != "confirm":
            line = bridge.stdout.readline()
            assert line, f"the bridge closed its output before asking: {log.read_text(errors='replace')}"
            events.append(json.loads(line))

        gone = time.time()
        # Counted, not timed: on Windows time.time() moves in steps of about 15 ms, so a call made just before the
        # question can carry the same time as this moment.
        before = len(_calls(calls))
        bridge.stdout.close()  # nobody reads the bridge any more
        bridge.stdin.close()  # and its input ends
        try:
            bridge.wait(timeout=ENDS_WITHIN)
            outlived = False
        except subprocess.TimeoutExpired:
            outlived = True
    finally:
        bridge.kill()
        bridge.wait()

    made = _calls(calls)
    after = [(kind, round(at - gone, 2)) for kind, at in made[before:]]
    assert not outlived and after == [], (
        f"outlived the app by {ENDS_WITHIN} s: {outlived}; calls after it was gone (kind, s): {after}")
    assert [kind for kind, _ in made] == ["model"], "one model call, then the question; nothing ran"


def _environment() -> dict:
    # No key reaches the stand-in: it calls no model.
    return {k: v for k, v in os.environ.items() if "KEY" not in k.upper() and "TOKEN" not in k.upper()}
