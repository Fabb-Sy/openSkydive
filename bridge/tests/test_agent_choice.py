import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from openskydive_bridge.agent_choice import COMPUTER_USE, FAST, MACOS_ONLY, Unavailable, UnknownAgent, build, choose
from openskydive_bridge.fast_agent import FastAgent
from openskydive_bridge.real_agent import RealAgent

from .test_session import Overlay, event

KEY = {"OPENROUTER_API_KEY": "a-key-for-tests"}
START = next(
    line
    for line in (Path(__file__).parents[2] / "protocol" / "fixtures.jsonl").read_text().splitlines()
    if '"type":"start"' in line
)


def test_without_the_variable_the_computer_use_agent_runs():
    assert choose(KEY) == (COMPUTER_USE, "OPENSKYDIVE_AGENT is not set")


def test_the_variable_chooses_either_agent():
    assert choose({"OPENSKYDIVE_AGENT": "fast"})[0] == FAST
    assert choose({**KEY, "OPENSKYDIVE_AGENT": " Computer-Use "})[0] == COMPUTER_USE


def test_an_unknown_name_is_an_error_that_lists_the_choices():
    with pytest.raises(UnknownAgent) as error:
        choose({"OPENSKYDIVE_AGENT": "quick"})
    assert str(error.value) == "Unknown agent 'quick' in OPENSKYDIVE_AGENT. Choose fast or computer-use."


def test_the_right_agent_is_built():
    assert isinstance(build({**KEY, "OPENSKYDIVE_AGENT": "fast"}, "darwin"), FastAgent)
    assert isinstance(build(KEY, "darwin"), RealAgent)
    assert isinstance(build(KEY, "win32"), RealAgent)
    assert isinstance(build({"OPENSKYDIVE_AGENT": "fast"}, "win32"), Unavailable)
    assert isinstance(build({"OPENSKYDIVE_AGENT": "quick"}, "darwin"), Unavailable)


def test_building_the_default_agent_loads_nothing_of_the_macos_agent():
    """On Linux and Windows the macOS agent's package and its click model's runtime are never imported."""
    code = (
        "import sys\n"
        "from openskydive_bridge.agent_choice import build\n"
        "for platform in ('linux', 'win32'):\n"
        "    build({}, platform)\n"
        "    build({'OPENSKYDIVE_AGENT': 'fast'}, platform)\n"
        "print(sorted(name for name in sys.modules if name.split('.')[0] in ('openskydive', 'mlx', 'mlx_vlm')))\n"
    )
    found = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parents[1])
    assert (found.returncode, found.stdout.strip()) == (0, "[]"), found.stderr


async def test_the_fast_agent_forced_on_windows_fails_each_run_with_the_reason():
    overlay = Overlay(build({"OPENSKYDIVE_AGENT": "fast"}, "win32"))
    await overlay.start()
    await overlay.until("failed")
    assert overlay.events[-1] == event("failed", reason=MACOS_ONLY, detail="nothing changed")


@pytest.mark.skipif(sys.platform != "darwin", reason="the fast agent is chosen on macOS only")
def test_the_bridge_reports_a_forced_fast_agent_without_its_key_as_a_failed_task():
    unset = ("OPENROUTER_API_KEY", "OPENSKYDIVE_PROVIDER")
    env = {name: value for name, value in os.environ.items() if name not in unset}
    bridge = subprocess.Popen(
        [sys.executable, "-m", "openskydive_bridge"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env={**env, "OPENSKYDIVE_AGENT": "fast"},
    )
    try:
        bridge.stdin.write(START + "\n")
        bridge.stdin.flush()
        events = []
        while not events or events[-1]["type"] != "failed":
            line = bridge.stdout.readline()
            assert line, "the bridge closed its output before reporting the failure"
            events.append(json.loads(line))
        bridge.stdin.close()
        assert bridge.wait(timeout=5) == 0
    finally:
        bridge.kill()
        bridge.stdout.close()
        bridge.stderr.close()
    assert [found["type"] for found in events] == ["thinking", "failed"]
    assert events[-1]["reason"] == "Set OPENROUTER_API_KEY to use the openrouter provider."
