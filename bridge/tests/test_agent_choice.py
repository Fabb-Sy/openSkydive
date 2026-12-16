import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from openskydive_bridge.agent_choice import COMPUTER_USE, FAST, MACOS_ONLY, Unavailable, UnknownAgent, build, choose
from openskydive_bridge.fast_agent import NO_KEY, FastAgent
from openskydive_bridge.real_agent import RealAgent

from .test_session import Overlay, event

KEY = {"ANTHROPIC_API_KEY": "a-key-for-tests"}
START = next(
    line
    for line in (Path(__file__).parents[2] / "protocol" / "fixtures.jsonl").read_text().splitlines()
    if '"type":"start"' in line
)


@pytest.mark.parametrize("platform, fast_installed", [("darwin", True), ("darwin", False), ("win32", True)])
def test_without_the_variable_the_computer_use_agent_runs_everywhere(platform, fast_installed):
    assert choose(KEY, platform, fast_installed) == (COMPUTER_USE, "OPENSKYDIVE_AGENT is not set")


def test_the_variable_forces_either_agent():
    assert choose({"OPENSKYDIVE_AGENT": "fast"}, "darwin", False)[0] == FAST
    assert choose({**KEY, "OPENSKYDIVE_AGENT": " Computer-Use "}, "darwin", True)[0] == COMPUTER_USE


def test_an_unknown_name_is_an_error_that_lists_the_choices():
    with pytest.raises(UnknownAgent) as error:
        choose({"OPENSKYDIVE_AGENT": "quick"}, "darwin", True)
    assert str(error.value) == "Unknown agent 'quick' in OPENSKYDIVE_AGENT. Choose fast or computer-use."


def test_the_right_agent_is_built():
    assert isinstance(build({**KEY, "OPENSKYDIVE_AGENT": "fast"}, "darwin", lambda: True), FastAgent)
    assert isinstance(build(KEY, "darwin", lambda: True), RealAgent)
    assert isinstance(build(KEY, "win32", lambda: True), RealAgent)
    assert isinstance(build({"OPENSKYDIVE_AGENT": "fast"}, "win32", lambda: False), Unavailable)
    assert isinstance(build({"OPENSKYDIVE_AGENT": "quick"}, "darwin", lambda: True), Unavailable)


async def test_the_fast_agent_forced_on_windows_fails_each_run_with_the_reason():
    overlay = Overlay(build({"OPENSKYDIVE_AGENT": "fast"}, "win32", lambda: False))
    await overlay.start()
    await overlay.until("failed")
    assert overlay.events[-1] == event("failed", reason=MACOS_ONLY, detail="nothing changed")


@pytest.mark.skipif(sys.platform != "darwin", reason="the fast agent is chosen on macOS only")
def test_the_bridge_reports_a_forced_fast_agent_without_its_key_as_a_failed_task():
    # Neither planner can run: the one that talks to Anthropic, or the one that takes the overlay's provider.
    unset = ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENSKYDIVE_PROVIDER")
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
    assert events[-1]["reason"] in (NO_KEY, "Set OPENROUTER_API_KEY to use the openrouter provider.")
