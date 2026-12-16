"""The fast agent behind the session, with a scripted stand-in where the agent would be.

The stand-in talks the way openskydive.agent.Agent does (agent/openskydive/agent.py): it
blocks the thread it is run on, reports a step, asks whether it may run, then reports how it went.
No model, no screen.
"""

import asyncio
import sys
import importlib.util
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from openskydive_bridge import model_config
from openskydive_bridge.fast_agent import (
    weights_folder,
    weights_present,
    NOT_INSTALLED,
    FastAgent,
    Touches,
    engine_note,
    named_app,
    overlay_pids,
    split_mode,
)
from openskydive_bridge.gate import Decision, Gate, is_input, needs_confirmation, presses_keys
from openskydive_bridge.pointer import Pointer, screen_point_in
from openskydive_bridge.preamble import with_preamble

from .test_session import Overlay, event

KEY = {"OPENROUTER_API_KEY": "a-key-for-tests"}
APPS = ("Calculator", "Notes", "Google Chrome")

# (title, code, action) as the agent writes them for each kind of step.
SEVEN = ("Click button 7", "app.element(22).click()", {"kind": "click", "element": "instance:A:1#22"})
EIGHT = ("Click button 8", "app.element(23).click()", {"kind": "click", "element": "instance:A:1#23", "centre": (300.0, 200.0)})
STAR = ("Click the star", "computer.click(at=(812, 440))", {"kind": "click", "target": "the star", "point": (812.0, 440.0)})
NAME = ("Type 'Ada' into text field Name", "app.element(3).focus(); computer.type_text('Ada')", {"kind": "type"})
WAIT = ("Wait 0.5 s", "time.sleep(0.5)", {"kind": "wait"})
QUIT = ("Press cmd+q [risky: key super+q quits the app]", "computer.press_key('cmd+q')", {"kind": "key"})
SUBMIT = ("Click button Go - the form is filled [risky: planner marked risky]", "app.element(9).click()", {"kind": "click"})


class StandIn:
    """Plays steps as the fast agent does; `fails` names titles whose step does not work."""

    def __init__(self, *steps, answer="12 times 7 is 84", status="done", fails=(), hold=False):
        self.steps = steps
        self.answer = answer
        self.status = status
        self.fails = fails
        self.options = {}
        self.app = "unset"
        self.task = None
        self.thread = None
        self.ran = []
        self.stops = []
        self.result = None
        self._stopped = threading.Event()
        self._hold = hold

    def build(self, **options):
        self.options = options
        return self

    def run(self, task, *, on_event, authorize):
        self.task, self.thread = task, threading.current_thread()
        for title, code, action in self.steps:
            if self._stopped.is_set():
                break
            on_event("tool_call", {"name": "computer", "arguments": {"code": code, "title": title}, "action": action})
            if not authorize(title, code):
                on_event("tool_error", {"name": "computer", "error": "declined by the user"})
                continue
            self.ran.append(title)
            if title in self.fails:
                on_event("tool_error", {"name": "computer", "error": "failed: the check did not hold"})
            else:
                on_event("tool_result", {"name": "computer", "result": "ok: sent", "ms": 1.0})
        if self._hold:
            self._stopped.wait(5)
        if self._stopped.is_set():
            self.result = SimpleNamespace(status="stopped")
            return "Stopped (external): stopped during a plan"
        self.result = SimpleNamespace(status=self.status)
        return self.answer

    def preview(self, task, *, on_event):
        self.task, self.thread = task, threading.current_thread()
        for number, (title, code, action) in enumerate(self.steps, 1):
            point = action.get("point") or action.get("centre")
            on_event("tool_call", {"name": "computer", "arguments": {"code": code, "title": title}, "action": action,
                                   "preview": True, "step": number, "point": list(point) if point else None})
        return self.answer

    def stop(self, reason="requested", detail=None):
        self.stops.append(reason)
        self._stopped.set()


async def allow(title, code):
    return True


def fast(stand_in, env=KEY, weights=True):
    return FastAgent(env, build=stand_in.build, apps=lambda: APPS, weights=lambda env: weights)


def overlay_for(stand_in, **settings):
    agent = fast(stand_in)
    return Overlay(agent, **settings), agent


async def test_steps_are_shown_as_they_run_and_the_answer_ends_the_task():
    stand_in = StandIn(SEVEN, NAME)
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("done")
    assert overlay.events == [
        event("thinking"),
        event("step", n=1, title="Click button 7", dry=False),
        event("thinking"),
        event("step", n=2, title="Type 'Ada' into text field Name", dry=False),
        event("thinking"),
        event("done", summary="12 times 7 is 84", steps=2),
    ]


async def test_the_agent_works_off_the_event_loop_and_reads_the_bare_request():
    stand_in = StandIn(SEVEN)
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("done")
    assert stand_in.thread is not threading.main_thread()
    assert stand_in.task == "Export this report"


async def test_a_step_that_does_not_work_is_not_the_end_of_the_run():
    stand_in = StandIn(SEVEN, NAME, fails=("Click button 7",))
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("done")
    assert not overlay.of("failed")
    assert [step.fields["title"] for step in overlay.of("step")] == ["Click button 7", "Type 'Ada' into text field Name"]


async def test_a_run_the_agent_could_not_finish_is_a_failure_with_its_reason():
    stand_in = StandIn(SEVEN, answer="Stopped (window_guard): another window covers Calculator", status="stopped")
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("failed")
    failed = overlay.of("failed")[0]
    assert failed.fields["reason"] == "Stopped (window_guard): another window covers Calculator"
    assert failed.fields["detail"] == "something may have changed; check the app"


async def test_a_dry_run_shows_the_whole_plan_and_runs_none_of_it():
    stand_in = StandIn(SEVEN, NAME, WAIT, answer="Would type Ada")
    overlay, _ = overlay_for(stand_in)
    await overlay.start(mode="dry")
    await overlay.until("done")
    assert stand_in.ran == []
    assert [(step.fields["title"], step.fields["dry"]) for step in overlay.of("step")] == [
        ("Click button 7", True),
        ("Type 'Ada' into text field Name", True),
        ("Wait 0.5 s", False),
    ]
    assert not overlay.of("failed")
    assert overlay.of("done")[0].fields["summary"] == "Would type Ada"
    assert stand_in.task == "Export this report"


async def test_guide_circles_each_step_whose_place_on_screen_is_known():
    stand_in = StandIn(STAR, EIGHT, SEVEN)
    overlay, _ = overlay_for(stand_in)
    await overlay.start(mode="guide")
    await overlay.until("done")
    assert stand_in.ran == []
    located, element, unplaced = overlay.of("guide")
    assert (located.fields["shape"], located.fields["x"], located.fields["y"]) == ("circle", 812 - 36, 440 - 36)
    assert (element.fields["shape"], element.fields["x"], element.fields["y"]) == ("circle", 300 - 36, 200 - 36)
    assert (unplaced.fields["shape"], unplaced.fields["title"]) == ("none", "Click button 7")


async def test_the_agent_is_told_to_carry_on_when_you_touch_the_mouse_and_the_session_hears_of_it():
    stand_in = StandIn(SEVEN)
    agent = fast(stand_in)
    await agent.run("Add 2 and 3", "c", lambda kind, data: None, allow)
    agent.hands_off._ignore_until = float("-inf")
    assert stand_in.options["on_user_input"]({"name": "mouse_moved"}) == "continue"
    agent.hands_off.tapping = True
    assert agent.hands_off.user_active()


async def test_one_agent_serves_every_run():
    built = []
    stand_in = StandIn(SEVEN)
    agent = FastAgent(
        KEY,
        build=lambda **options: built.append(options) or stand_in,
        apps=lambda: APPS,
        weights=lambda env: True,
    )
    await agent.run("Add 2 and 3", "a", lambda kind, data: None, allow)
    await agent.run("Add 4 and 5", "b", lambda kind, data: None, allow)
    assert len(built) == 1


async def test_a_step_the_agent_marks_risky_is_asked_about_and_runs_on_yes():
    stand_in = StandIn(QUIT, SEVEN)
    overlay, _ = overlay_for(stand_in, keys_timeout=0.01)
    await overlay.start()
    await overlay.until("confirm")
    assert overlay.of("step") == []
    await overlay.send("answer", task="t1", id=overlay.of("confirm")[0].fields["id"], allow=True)
    await overlay.until("done")
    assert stand_in.ran == [QUIT[0], SEVEN[0]]


async def test_a_risky_step_answered_no_is_skipped_and_the_run_goes_on():
    stand_in = StandIn(SUBMIT, SEVEN)
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("confirm")
    await overlay.send("answer", task="t1", id=overlay.of("confirm")[0].fields["id"], allow=False)
    await overlay.until("done")
    assert stand_in.ran == [SEVEN[0]]
    assert not overlay.of("failed")


async def test_stop_reaches_the_agent_while_it_works():
    stand_in = StandIn(SEVEN, hold=True)
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("step")
    async with asyncio.timeout(2):
        await overlay.send("stop", task="t1")
    assert stand_in.stops == ["external"]
    assert overlay.events[-1] == event("stopped")
    assert not overlay.of("done") and not overlay.of("failed")


async def test_stop_reaches_the_agent_while_a_question_is_open():
    stand_in = StandIn(QUIT, SEVEN)
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("confirm")
    async with asyncio.timeout(2):
        await overlay.send("stop", task="t1")
    assert stand_in.stops == ["external"]
    assert stand_in.ran == []
    assert overlay.events[-1] == event("stopped")


async def test_your_mouse_pauses_the_run_and_resume_carries_on():
    stand_in = StandIn(SEVEN)
    agent = fast(stand_in)
    overlay = Overlay(agent, hands_off=agent.hands_off)
    await overlay.start()
    await overlay.until("done")  # a first run, so that the start's grace is not what is tested below
    stand_in.steps, stand_in.ran = (SEVEN, NAME), []
    agent.hands_off._ignore_until = float("-inf")
    agent.hands_off.touched()
    await overlay.send("follow_up", task="t1", text="And again")
    agent.hands_off._ignore_until = float("-inf")
    await overlay.until("paused")
    assert stand_in.ran == [] and stand_in.stops == []
    await overlay.send("resume", task="t1")
    await overlay.until("done", count=2)
    assert stand_in.ran == [SEVEN[0], NAME[0]] and stand_in.stops == []


async def test_the_click_that_answers_a_question_does_not_pause_or_end_the_run():
    stand_in = StandIn(QUIT, SEVEN)
    agent = fast(stand_in)
    overlay = Overlay(agent, hands_off=agent.hands_off, keys_timeout=0.01)
    await overlay.start()
    await overlay.until("confirm")
    agent.hands_off.touched()  # the mouse on its way to the Allow button
    await asyncio.sleep(0.03)
    assert not overlay.of("paused")
    await overlay.send("answer", task="t1", id=overlay.of("confirm")[0].fields["id"], allow=True)
    await overlay.until("done")
    assert stand_in.ran == [QUIT[0], SEVEN[0]] and stand_in.stops == [] and not overlay.of("paused")


async def test_a_follow_up_tells_the_planner_what_came_before():
    stand_in = StandIn(SEVEN)
    overlay, _ = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("done")
    await overlay.send("follow_up", task="t1", text="Now add 1")
    await overlay.until("done", count=2)
    assert stand_in.task == (
        'Earlier in this task you were asked: "Export this report". It ended with: "12 times 7 is 84". '
        "Carry on from there.\n\nNow add 1"
    )


async def test_a_missing_key_is_a_failure_in_plain_words():
    overlay = Overlay(fast(StandIn(SEVEN), env={}))
    await overlay.start()
    await overlay.until("failed")
    reason = "Set OPENROUTER_API_KEY to use the openrouter provider."
    assert overlay.events[-1] == event("failed", reason=reason, detail="nothing changed")


async def test_the_overlays_provider_and_model_reach_the_planner_by_name_never_by_key():
    stand_in = StandIn(SEVEN)
    env = {"OPENROUTER_API_KEY": "a-key-for-tests", "OPENSKYDIVE_MODEL": "anthropic/claude-sonnet-5.5"}
    await fast(stand_in, env=env).run("Add 2 and 3", "c", print, allow)
    assert stand_in.options["provider"] == "openrouter"
    assert stand_in.options["model"] == "anthropic/claude-sonnet-5.5"
    assert "a-key-for-tests" not in repr(stand_in.options)


async def test_the_anthropic_provider_chosen_in_settings_reaches_the_planner_the_same_way():
    stand_in = StandIn(SEVEN)
    env = {"OPENSKYDIVE_PROVIDER": "anthropic", "OPENSKYDIVE_MODEL": "claude-sonnet-5-5", "ANTHROPIC_API_KEY": "k"}
    await fast(stand_in, env=env).run("Add 2 and 3", "c", print, allow)
    assert (stand_in.options["provider"], stand_in.options["model"]) == ("anthropic", "claude-sonnet-5-5")


async def test_the_anthropic_provider_without_its_key_fails_in_the_providers_words():
    overlay = Overlay(fast(StandIn(SEVEN), env={"OPENSKYDIVE_PROVIDER": "anthropic"}))
    await overlay.start()
    await overlay.until("failed")
    reason = "Set ANTHROPIC_API_KEY to use the anthropic provider."
    assert overlay.events[-1] == event("failed", reason=reason, detail="nothing changed")


async def test_without_the_click_models_weights_a_run_fails_and_names_the_command_that_gets_them():
    stand_in = StandIn(SEVEN)
    overlay = Overlay(fast(stand_in, weights=False))
    await overlay.start()
    await overlay.until("failed")
    reason = (
        "The click model is not downloaded yet. Run this once in a terminal: "
        'hf download microsoft/GUI-Actor-2B-Qwen2-VL --include "*.json" "*.safetensors" "*.txt"'
    )
    assert overlay.events[-1] == event("failed", reason=reason, detail="nothing changed")
    assert stand_in.options == {}


def test_the_weights_are_looked_for_where_the_hugging_face_tools_keep_them(tmp_path):
    env = {"HF_HOME": str(tmp_path)}
    folder = tmp_path / "hub" / "models--microsoft--GUI-Actor-2B-Qwen2-VL"
    assert weights_folder(env) == folder
    assert weights_folder({"HF_HUB_CACHE": str(tmp_path / "hub")}) == folder
    assert not weights_present(env)
    (folder / "snapshots" / "abc").mkdir(parents=True)
    (folder / "snapshots" / "abc" / "model.safetensors").write_bytes(b"")
    assert weights_present(env)


@pytest.mark.skipif(importlib.util.find_spec("openskydive") is not None, reason="the fast agent is installed")
async def test_a_missing_package_is_a_failure_in_plain_words():
    overlay = Overlay(FastAgent(KEY, weights=lambda env: True))
    await overlay.start()
    await overlay.until("failed")
    assert overlay.events[-1] == event("failed", reason=NOT_INSTALLED, detail="nothing changed")


async def test_closing_stops_a_run_in_flight():
    stand_in = StandIn(SEVEN, hold=True)
    overlay, agent = overlay_for(stand_in)
    await overlay.start()
    await overlay.until("step")
    await agent.close()
    assert stand_in.stops == ["external"]
    await overlay.session.close()


def test_the_app_named_in_the_request_is_the_one_to_act_in():
    assert named_app("Compute 12 times 7 in Calculator", APPS) == "Calculator"
    assert named_app("Open Google Chrome, then Notes", APPS) == "Google Chrome"
    assert named_app("take notes on the calculator", APPS) is None
    assert named_app("Export this report", APPS) is None


async def test_the_named_app_or_the_one_forced_reaches_the_agent():
    stand_in = StandIn()
    await fast(stand_in).run("Add 2 and 3 in Calculator", "c", lambda kind, data: None, allow)
    assert stand_in.app == "Calculator"
    await fast(stand_in, env={**KEY, "OPENSKYDIVE_FAST_APP": "Notes"}).run("Add 2 and 3 in Calculator", "c", print, allow)
    assert stand_in.app == "Notes"
    await fast(stand_in).run("Add 2 and 3", "c", lambda kind, data: None, allow)
    assert stand_in.app is None


@pytest.mark.parametrize("mode", ["act", "dry", "guide"])
def test_the_mode_is_read_back_from_the_preamble(mode):
    assert split_mode(with_preamble(mode, "Export this report")) == (mode, "Export this report")


def test_a_query_without_a_preamble_is_acted_on_as_it_is():
    assert split_mode("Export this report") == ("act", "Export this report")


def test_outside_a_fast_run_the_desktops_idle_time_says_whether_you_are_active():
    now = [100.0]
    touches = Touches(clock=lambda: now[0])
    assert not touches.user_active()
    touches.otherwise(lambda: 0.5)
    assert touches.user_active()
    touches.touched()
    touches.otherwise(lambda: 60.0)
    assert not touches.user_active()


async def test_the_tap_is_the_watch_only_while_the_fast_agent_runs():
    seen = []

    class Watching(StandIn):
        def run(self, task, *, on_event, authorize):
            seen.append(agent.hands_off.tapping)
            return super().run(task, on_event=on_event, authorize=authorize)

    agent = fast(Watching(SEVEN))
    await agent.run("Add 2 and 3", "c", lambda kind, data: None, allow)
    assert seen == [True] and agent.hands_off.tapping is False


def test_a_touch_counts_until_it_is_old_or_was_the_press_that_started_the_run():
    now = [100.0]
    touches = Touches(clock=lambda: now[0])
    touches.tapping = True
    assert not touches.user_active()
    touches.touched()
    assert touches.user_active()
    now[0] += 5
    assert not touches.user_active()
    touches.touched()
    touches.started()
    assert not touches.user_active()
    now[0] += 2.5
    touches.touched()
    assert touches.user_active()


# What gate.py reads in each kind of step the agent writes (openskydive.agent.action_code).
INPUT_CODES = [
    "computer.click(at=(812, 440))",
    "app.element(22).click()",
    "computer.click(ClickOption(count=2), at=(812, 440))",
    "app.element(22).click(ClickOption(count=2))",
    "computer.type_text('Ada')",
    "app.element(3).focus(); computer.type_text('Ada')",
    "computer.press_key('return')",
    "app.element(3).press_key('cmd+a')",
    "computer.scroll('down', at=(400, 300), pages=0.3)",
    "computer.drag((10, 20), (30, 40))",
]


@pytest.mark.parametrize("code", INPUT_CODES)
def test_every_step_that_acts_is_input_to_the_gate(code):
    assert is_input(code)
    assert Gate("dry").check("Click", code) == Decision.REFUSE
    assert Gate("act").check("Click", code) == Decision.ALLOW


def test_a_wait_is_not_input():
    assert not is_input("time.sleep(0.5)")


def test_only_key_steps_ask_the_app_to_let_go_of_esc():
    assert [code for code in INPUT_CODES if presses_keys(code)] == [
        "computer.press_key('return')",
        "app.element(3).press_key('cmd+a')",
    ]


@pytest.mark.parametrize("step", [QUIT, SUBMIT])
def test_the_agents_own_risky_mark_needs_confirmation(step):
    title, code, _ = step
    assert needs_confirmation(title, code)
    assert Gate("act").check(title, code) == Decision.CONFIRM


def test_a_risky_word_in_an_ordinary_title_still_needs_confirmation():
    assert needs_confirmation("Click button Send - the reply is written", "app.element(5).click()")


def test_the_risky_mark_on_a_wait_asks_nothing():
    assert not needs_confirmation("Wait 1 s [risky: planner marked risky]", "time.sleep(1)")


def test_a_screen_point_needs_no_screenshot_to_be_placed():
    code = "computer.click(at=(812, 440))  # screen point (812, 440)"
    assert screen_point_in(code) == (812, 440)
    assert Pointer(screen=None).place(code) == (812, 440)
    assert screen_point_in("computer.click(at=(812, 440))") is None


FAST_AGENT = Path(__file__).parents[2] / "agent"


def test_the_agents_planner_reads_the_providers_the_way_the_bridge_does():
    """The planner picks its endpoint from the bridge's variables itself; skipped where it cannot be imported."""
    sys.path.insert(0, str(FAST_AGENT))
    try:
        planner = pytest.importorskip("openskydive.planner.model")
    finally:
        sys.path.remove(str(FAST_AGENT))
    assert planner.PROVIDER_VARIABLE == model_config.PROVIDER_VARIABLE
    assert planner.MODEL_VARIABLE == model_config.MODEL_VARIABLE
    assert planner.CUSTOM_BASE_VARIABLE == model_config.CUSTOM_BASE_VARIABLE
    assert planner.CUSTOM_KEY_VARIABLE == model_config.CUSTOM_KEY_VARIABLE
    theirs = {**planner.OPENAI_PROVIDERS, "anthropic": (None, "ANTHROPIC_API_KEY")}
    ours = model_config._PROVIDERS
    assert set(theirs) == set(ours)
    for name, (address, key) in ours.items():
        assert theirs[name][1] == key
        assert name == "anthropic" or theirs[name][0] == address
    env = {"OPENSKYDIVE_PROVIDER": "openrouter", "OPENSKYDIVE_MODEL": "some/model", "OPENROUTER_API_KEY": "k"}
    chosen = planner.make_model(env=env)
    assert (chosen.model, chosen.api_base) == ("some/model", "https://openrouter.ai/api/v1")
    assert chosen.api_key_env == "OPENROUTER_API_KEY"  # the name; the planner reads the key when it calls
    assert chosen.strict is False  # OpenRouter is sent tools without `strict`
    assert planner.provider({"OPENSKYDIVE_PROVIDER": "anthropic", "OPENROUTER_API_KEY": "k"}) == "anthropic"


def test_the_agent_still_writes_its_steps_the_way_these_tests_assume():
    """Ties the strings above to the real agent's wording; skipped where it cannot be imported."""
    sys.path.insert(0, str(FAST_AGENT))
    try:
        agent = pytest.importorskip("openskydive.agent")
        from openskydive.actions import Action
    finally:
        sys.path.remove(str(FAST_AGENT))
    point = (812.0, 440.0)
    written = [
        agent.action_code(Action("click", point=point)),
        agent.action_code(Action("click", element="a#22"), "22"),
        agent.action_code(Action("double_click", point=point)),
        agent.action_code(Action("double_click", element="a#22"), "22"),
        agent.action_code(Action("type", text="Ada")),
        agent.action_code(Action("type", text="Ada", element="a#3"), "3"),
        agent.action_code(Action("key", text="return")),
        agent.action_code(Action("key", text="cmd+a", element="a#3"), "3"),
        agent.action_code(Action("scroll", point=(400.0, 300.0), dy=3)),
        agent.action_code(Action("drag", point=(10.0, 20.0), to_point=(30.0, 40.0))),
    ]
    assert written == INPUT_CODES
    assert agent.action_code(Action("wait", seconds=0.5)) == "time.sleep(0.5)"
    assert agent.action_title(Action("key", text="cmd+q"), why="key super+q quits the app") == QUIT[0]


def test_the_overlay_is_the_process_that_started_the_bridge_unless_one_is_named():
    assert overlay_pids({}, parent=lambda: 4242) == (4242,)
    assert overlay_pids({"OPENSKYDIVE_OVERLAY_PID": "77"}, parent=lambda: 4242) == (77,)
    assert overlay_pids({"OPENSKYDIVE_OVERLAY_PID": "0"}, parent=lambda: 4242) == ()
    assert overlay_pids({}, parent=lambda: 1) == ()


async def test_the_overlays_process_reaches_the_agent():
    stand_in = StandIn()
    await fast(stand_in, env={**KEY, "OPENSKYDIVE_OVERLAY_PID": "77"}).run("Add 2 and 3", "c", print, allow)
    assert stand_in.options["ignore_window_pids"] == (77,)


async def test_the_agent_picks_its_click_model_unless_one_is_forced():
    stand_in = StandIn()
    await fast(stand_in).run("Add 2 and 3", "c", print, allow)
    assert "engine" not in stand_in.options
    await fast(stand_in, env={**KEY, "OPENSKYDIVE_FAST_ENGINE": "gui-actor"}).run("Add 2 and 3", "c", print, allow)
    assert stand_in.options["engine"] == "gui-actor"


def test_the_log_says_which_click_model_runs_and_why_it_is_not_the_faster_one():
    assert engine_note("gui-actor-mlx", "") == "Click model: gui-actor-mlx (MLX, the faster engine on Apple silicon)"
    assert engine_note("gui-actor", "") == (
        "Click model: gui-actor (PyTorch; the faster MLX engine needs Apple silicon and the mlx-vlm package)"
    )
    assert engine_note("gui-actor", "gui-actor") == "Click model: gui-actor (OPENSKYDIVE_FAST_ENGINE asks for it)"
