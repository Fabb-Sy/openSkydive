"""Stream steps against a fake screen, a scripted engine (TEST ONLY: it reads pixel values, which
no real engine may do) and the real ClickLoop and Executor."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from openskydive.actions import Action
from openskydive.executor import Executor, Rules
from openskydive.loop.plan_run import PlanRunner
from openskydive.loop.stream_step import Presence, run_stream_step
from openskydive.planner.plan import Expect, PlanDecision, PlanStep, StreamSpec, validate_plan
from openskydive.planner.planner import InvalidAction
from openskydive.planner.observe import make_observation

from .standin import FakeScreen, Point

REGION = (100.0, 100.0, 400.0, 400.0)
VALUE = {"target": 255, "ok": 200, "done": 100}


class SceneEngine:
    """Scripted: finds the block painted with the value that stands for the description."""

    test_only = True
    name = "test-scene"
    side = 448

    def __init__(self, delay_s=0.01):
        self.delay_s, self.asked = delay_s, []

    def locate(self, pixels, instruction):
        self.asked.append(instruction)
        time.sleep(self.delay_s)
        m = pixels[..., 0] == VALUE[instruction]
        if not m.any():
            return Point(0.5, 0.5, 0.0)
        ys, xs = np.nonzero(m)
        return Point((xs.min() + xs.max() + 1) / 2, (ys.min() + ys.max() + 1) / 2, 0.9)


class Board:
    """The page and the executor's driver: a target that comes back ``gap_s`` after each hit, an
    OK box that must be clicked away, a done marker after ``total`` hits."""

    def __init__(self, screen, gap_s=0.05, total=None, seed=1):
        self.screen, self.gap_s, self.total = screen, gap_s, total
        self.rng = np.random.default_rng(seed)
        self.lock = threading.Lock()
        self.hits = self.oks = self.misses = 0
        self.clicks: list[tuple[float, float]] = []

    def put(self, what, x=None, y=None, size=20):
        with self.lock:
            if x is None:
                x, y = (int(v) for v in self.rng.integers(30, 350, 2))
            self.screen.pixels[y:y + size, x:x + size] = VALUE[what]
            self.screen.show()

    def clear(self, what):
        self.screen.pixels[self.screen.pixels[..., 0] == VALUE[what]] = 0
        self.screen.show()

    def noise(self, x=380, y=380):
        """Something unrelated changes in a corner."""
        with self.lock:
            self.screen.pixels[y:y + 6, x:x + 6, 1] += 37
            self.screen.show()

    def _next(self):
        self.put("done" if self.total is not None and self.hits >= self.total else "target")

    def click(self, x, y):
        time.sleep(0.02)
        self.clicks.append((x, y))
        with self.lock:
            v = int(self.screen.pixels[int(y - REGION[1]), int(x - REGION[0]), 0])
            if v == VALUE["target"]:
                self.hits += 1
                self.clear("target")
                threading.Timer(self.gap_s, self._next).start()
            elif v == VALUE["ok"]:
                self.oks += 1
                self.clear("ok")
            else:
                self.misses += 1
        time.sleep(0.02)


def setup(**board):
    screen = FakeScreen(w=400, h=400, region=REGION)
    screen.show()
    b = Board(screen, **board)
    ex = Executor(b, Rules(region=REGION, time_limit_s=30, max_rate_hz=100, min_confidence=0)).start()
    return screen, b, ex


def go(spec, screen, ex, engine=None, **kw):
    return run_stream_step(spec, stream=screen, executor=ex, presence=Presence(engine or SceneEngine()), **kw)


def test_when_waits_for_the_target_then_clicks_it_once():
    screen, b, ex = setup(gap_s=0.05)
    threading.Timer(0.25, b.put, args=("target",)).start()
    r = go(StreamSpec("when", "target", 3.0), screen, ex)
    assert (r.status, r.ended_by) == ("ok", "effect")
    assert b.hits == 1 and b.misses == 0
    assert r.clicks == {"target": 1} and r.effective == {"target": 1}
    assert r.absent >= 1  # it looked before the target was there and clicked nothing
    assert 0.25 <= r.seconds < 1.5
    time.sleep(0.3)  # the target comes back 50 ms after the hit: the step is over, nothing clicks it
    assert b.hits == 1 and ex.running
    clicked = [t for t in r.telemetry if t["clicked"]]
    assert len(clicked) == 1 and clicked[0]["for"] == "target" and clicked[0]["looks"][0]["present"]
    ex.stop()


def test_when_times_out_without_a_click_if_the_target_never_appears():
    screen, b, ex = setup()
    b.put("ok", 50, 50)  # something else is on screen, and things keep changing
    t = threading.Timer(0.2, b.noise)
    t.start()
    r = go(StreamSpec("when", "target", 0.6), screen, ex)
    assert (r.status, r.ended_by) == ("timeout", "seconds")
    assert b.clicks == [] and r.clicks == {} and r.cycles >= 2 and r.absent == r.cycles
    assert "not seen" in r.detail and ex.running
    ex.stop()


def test_when_ignores_changes_elsewhere_and_retries_a_click_without_effect():
    # The engine's first answer is off the target (a miss): the step must not count the unrelated
    # change in the corner as the click's effect, and must click again.
    screen, b, ex = setup()
    b.put("target", 40, 40)

    class OffOnce(SceneEngine):
        def locate(self, pixels, instruction):
            p = super().locate(pixels, instruction)
            return Point(p.x + 150, p.y + 150, p.confidence) if len(self.asked) == 1 else p

    threading.Timer(0.15, b.noise).start()
    r = go(StreamSpec("when", "target", 3.0), screen, ex, OffOnce())
    assert r.status == "ok" and b.misses == 1 and b.hits == 1
    assert r.clicks == {"target": 2} and r.effective == {"target": 1}
    ex.stop()


def test_while_clicks_every_target_until_the_count():
    screen, b, ex = setup(gap_s=0.06)
    b.put("target")
    r = go(StreamSpec("while", "target", 5.0, count=4), screen, ex)
    assert (r.status, r.ended_by) == ("ok", "count")
    assert b.hits == 4 and b.misses == 0 and r.effective == {"target": 4}
    ex.stop()


def test_while_ends_when_the_until_thing_shows_up_and_handles_also():
    screen, b, ex = setup(gap_s=0.06, total=3)
    b.put("target")
    threading.Timer(0.1, b.put, args=("ok", 300, 300)).start()  # a box to click away, whenever it comes
    r = go(StreamSpec("while", "target", 5.0, also=("ok",), until="done"), screen, ex)
    assert (r.status, r.ended_by) == ("ok", "until")
    assert b.hits == 3 and b.oks == 1 and b.misses == 0
    assert r.clicks == {"target": 3, "ok": 1} and r.effective == {"target": 3, "ok": 1}
    ex.stop()


def test_while_for_a_set_time_is_ok_but_an_unmet_end_condition_is_a_timeout():
    screen, b, ex = setup(gap_s=0.05)
    b.put("target")
    r = go(StreamSpec("while", "target", 0.5), screen, ex)
    assert (r.status, r.ended_by) == ("ok", "seconds") and b.hits >= 2
    r = go(StreamSpec("while", "target", 0.4, until="done"), screen, ex)
    assert (r.status, r.ended_by) == ("timeout", "seconds") and "end condition" in r.detail
    ex.stop()


def test_stop_by_the_user_ends_the_step_at_once():
    screen, b, ex = setup(gap_s=0.05)
    b.put("target")
    threading.Timer(0.3, lambda: ex.stop("user_input", "mouse moved")).start()
    t0 = time.monotonic()
    r = go(StreamSpec("while", "target", 10.0), screen, ex)
    assert (r.status, r.ended_by) == ("stopped", "stopped") and time.monotonic() - t0 < 1.5
    n = b.hits
    time.sleep(0.2)
    assert b.hits == n and not ex.running  # nothing after the stop


def test_stopped_callback_ends_the_step_and_leaves_the_executor_running():
    screen, b, ex = setup()
    flag = threading.Event()
    threading.Timer(0.2, flag.set).start()
    r = go(StreamSpec("when", "target", 10.0), screen, ex, stopped=flag.is_set)
    assert r.status == "stopped" and ex.running and b.clicks == []
    ex.stop()


def test_a_click_that_would_land_on_another_window_is_not_sent():
    screen, b, ex = setup()
    b.put("target", 40, 40)
    r = go(StreamSpec("when", "target", 3.0), screen, ex, place_check=lambda pts: "topmost window is Other")
    assert (r.status, r.ended_by) == ("blocked", "window_guard") and "Other" in r.detail
    assert b.clicks == [] and ex.running
    ex.stop()


def test_a_click_on_the_windows_own_buttons_is_dropped_and_the_step_goes_on():
    from openskydive.loop.stream_step import window_buttons

    screen, b, ex = setup()
    b.put("target", 30, 20)  # where a window at (0, 0) has its close, minimise and zoom buttons
    threading.Timer(0.6, lambda: (b.clear("target"), b.put("target", 200, 200))).start()
    r = go(StreamSpec("when", "target", 5.0), screen, ex, refuse=window_buttons(lambda: REGION))
    assert (r.status, r.ended_by) == ("ok", "effect") and r.refused >= 1
    assert len(b.clicks) == 1 and b.hits == 1
    ex.stop()


def test_presence_needs_the_models_yes_on_the_frame_and_on_the_spot_it_pointed_at():
    asked = []

    class Looker:  # yes-minus-no logits: (whole frame, crop around the point)
        answers = {"there": (3.0, 1.5), "lookalike": (2.0, -1.0), "no": (-2.0, 9.0), "later": (1.0, 1.0)}

        def look_many(self, pixels, asks):
            out = []
            for description, question in asks:
                assert description in question
                crop = pixels.shape[0] == 224
                asked.append((description, "crop" if crop else "frame"))
                out.append(SimpleNamespace(point=Point(300.0, 250.0, 0.2), yes=self.answers[description][crop]))
            return out

    px = np.zeros((600, 800, 4), np.uint8)
    p = Presence(Looker())
    assert p.look(px, "there").present and p.look(px, "there").evidence["verify"] == 1.5
    assert not p.look(px, "lookalike").present  # visible, says the frame; not it, says the spot
    assert not p.look(px, "no").present
    del asked[:]
    seen = p.look_all(px, ["no", "lookalike", "there", "later"])
    assert [s.present for s in seen] == [False, False, True, False]
    # one pass over the frame for all four; a closer look only at those the frame said yes to,
    # and none after the first that is there
    assert asked == [("no", "frame"), ("lookalike", "frame"), ("there", "frame"), ("later", "frame"),
                     ("lookalike", "crop"), ("there", "crop")]


# ---- in a plan ---------------------------------------------------------------------------------

def plan_runner(plans, screen, ex, **kw):
    it, notes = iter(plans), []

    def plan(task, obs, history, note=""):
        notes.append(note)
        return PlanDecision(next(it), latency_ms=1.0)

    def run_stream(spec, action):
        return go(spec, screen, ex)

    r = PlanRunner(observe=lambda: SimpleNamespace(summary=lambda: {}, frame=screen.latest()), plan=plan,
                   execute=lambda a: {"ok": True, "detail": "ran"}, stream=screen, stopped=lambda: not ex.running,
                   run_stream=run_stream, log=lambda *a, **k: None, **kw)
    return r, notes


def stream_step(spec):
    return PlanStep(Action(kind="click", target=spec.target, seconds=spec.seconds), Expect(), spec)


def test_a_plan_with_a_stream_step_needs_one_planner_call():
    screen, b, ex = setup(gap_s=0.05, total=3)
    b.put("target")
    r, notes = plan_runner([[stream_step(StreamSpec("while", "target", 5.0, until="done")),
                             PlanStep(Action(kind="done", text="collected"))]], screen, ex)
    run = r.run("collect them")
    assert run.status == "done" and r.planner_calls == 1 and b.hits == 3
    assert run.steps[0].result.startswith("ok: stream while: until")
    ex.stop()


def test_a_stream_step_that_times_out_goes_back_to_the_planner_with_what_happened():
    screen, b, ex = setup()
    r, notes = plan_runner([[stream_step(StreamSpec("when", "target", 0.3)), PlanStep(Action(kind="done", text="x"))],
                            [PlanStep(Action(kind="ask", text="it never came"))]], screen, ex)
    run = r.run("click it when it comes")
    assert run.status == "ask" and r.planner_calls == 2
    assert "did not finish" in notes[1] and "not seen" in notes[1]
    ex.stop()


def test_a_stop_during_a_stream_step_ends_the_run():
    screen, b, ex = setup()
    threading.Timer(0.2, lambda: ex.stop("user_input")).start()
    r, notes = plan_runner([[stream_step(StreamSpec("when", "target", 10.0))]], screen, ex)
    run = r.run("wait")
    assert run.status == "stopped" and r.planner_calls == 1


def test_without_a_stream_runner_the_planner_is_told():
    screen, b, ex = setup()
    r, notes = plan_runner([[stream_step(StreamSpec("when", "target", 1.0))], [PlanStep(Action(kind="ask", text="?"))]],
                           screen, ex)
    r.run_stream = None
    r.run("x")
    assert "cannot carry those out" in notes[1]
    ex.stop()


def test_agent_announces_a_stream_step_authorizes_it_once_and_keeps_its_telemetry(tmp_path):
    from openskydive.agent import Agent

    screen, b, ex = setup(gap_s=0.05)
    b.put("target", 40, 40)
    agent = Agent(locator=SceneEngine())
    agent.load_engine()
    agent.transcript = tmp_path / "run_task.jsonl"
    events, asked = [], []
    allow = [True]
    tr = SimpleNamespace(stream=screen, wait_resumed=lambda: True, should_stop=lambda: not ex.running,
                         ask=lambda title, code: (asked.append((title, code)) or allow[0], "declined"))
    scope = SimpleNamespace(guard=lambda: SimpleNamespace(check=lambda pts: None), region=(0.0, 0.0, 10.0, 10.0))
    emit = lambda kind, data: events.append((kind, data))  # noqa: E731
    spec = StreamSpec("while", "target", 5.0, also=("ok",), count=2)
    r = agent._stream_step(spec, tr, ex, scope, emit, lambda t, c: True, [])
    assert r.ok and b.hits == 2 and len(asked) == 1  # one question for the whole step, not one per click
    assert [k for k, _ in events] == ["tool_call", "tool_result"]
    code = events[0][1]["arguments"]["code"]
    assert code == "stream.while_('target').also('ok').count(2).click(timeout=5)"
    assert "took effect" in events[1][1]["result"]
    lines = (tmp_path / "run_task.stream1.jsonl").read_text().splitlines()
    assert len(lines) == r.cycles and '"looks"' in lines[0]
    allow[0] = False
    r = agent._stream_step(spec, tr, ex, scope, emit, lambda t, c: False, [])
    assert r.status == "blocked" and b.hits == 2 and events[-1][0] == "tool_error"
    ex.stop()


# ---- the planner's side ------------------------------------------------------------------------

OBS = make_observation("", None, app="Test")


def step(**kw):
    base = {"kind": "click", "element": None, "target": "the green circle", "to_target": None, "text": None,
            "dx": None, "dy": None, "seconds": 30, "risky": False, "reason": "r",
            "expect": {"kind": "none", "text": None}, "stream": "while", "also": [], "until": None, "count": None}
    return {**base, **kw}


def test_validate_plan_reads_stream_steps():
    steps = validate_plan({"steps": [
        step(stream="when", seconds=20, target="the OK button"),
        step(also=["the OK button of a dialog"], until="the word Done", count=10, seconds=90),
        step(stream="none", seconds=None, target="the Start button", expect={"kind": "screen_change", "text": None}),
    ]}, OBS)
    assert steps[0].stream == StreamSpec("when", "the OK button", 20.0)
    assert steps[1].stream == StreamSpec("while", "the green circle", 90.0, ("the OK button of a dialog",), "the word Done", 10)
    assert steps[1].action.kind == "click" and steps[1].action.target == "the green circle"
    assert steps[2].stream is None and steps[2].expect.kind == "screen_change"
    assert "until 'the word Done' appears or 10 clicks or 90 s" in steps[1].stream.describe()


@pytest.mark.parametrize("bad, why", [
    (dict(seconds=None), "needs seconds"), (dict(seconds=500), "needs seconds"),
    (dict(kind="type", text="x", target=None), "kind `click`"), (dict(risky=True), "cannot be risky"),
    (dict(stream="when", until="the word Done"), "clicks once"), (dict(stream="when", count=2), "clicks once"),
    (dict(also=["a", "b", "c"]), "at most"), (dict(stream="sometimes"), "stream must be"),
    (dict(stream="none", seconds=None, until="x"), "stream steps only"), (dict(count=1.5), "whole number"),
])
def test_validate_plan_rejects_malformed_stream_steps(bad, why):
    with pytest.raises(InvalidAction, match=why):
        validate_plan({"steps": [step(**bad)]}, OBS)


def test_plan_tool_schema_is_strict_and_lists_the_stream_fields():
    from openskydive.planner.plan import PLAN_TOOL
    item = PLAN_TOOL["input_schema"]["properties"]["steps"]["items"]
    assert item["additionalProperties"] is False and set(item["required"]) == set(item["properties"])
    assert {"stream", "also", "until", "count"} <= set(item["properties"])
