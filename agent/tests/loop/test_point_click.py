"""Element clicks as point clicks: the choice between the two paths and the staleness rule.

Scripted observations only: a fake tree read whose element details carry bounds, a fake screen,
a fake driver, the real Executor and TaskRun.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from openskydive.actions import Action
from openskydive.executor import Executor, Rules
from openskydive.loop import guard as guard_mod
from openskydive.loop.plan_run import PlanRunner
from openskydive.loop.point_click import changed_inside, choose, element_bounds
from openskydive.loop.task_run import Scope, TaskRun
from openskydive.loop.windows import Window
from openskydive.planner.plan import Expect, PlanDecision, PlanStep

from .standin import FakeScreen
from .test_task_run import SEL, TREE, FakeDriver

REGION = (100.0, 100.0, 64.0, 64.0)
# Element 5 (button OK): a 20x10 box whose centre is (130, 115); 6 is the text field.
BOUNDS = {5: (120, 110, 20, 10), 6: (104, 140, 40, 12)}


class Read:
    """A tree read with per-element details, shaped like computer_use's observation."""

    def __init__(self, bounds=BOUNDS, extra=None, text=TREE):
        self.text, self.bounds, self.extra = text, dict(bounds), extra or {}

    def read_details(self, element):
        b = self.bounds.get(element)
        lines = [f"{element} native element", '\t"role": "button"']
        lines += [f"\t{line}" for line in self.extra.get(element, ['"states.enabled": true'])]
        if b is not None:
            geo = b if isinstance(b, dict) else {"space": "macos:screen", "x": b[0], "y": b[1], "width": b[2],
                                                 "height": b[3], "valid": True}
            lines.append(f'\t"geometry.bounds": {json.dumps(geo, separators=(",", ":"))}')
        return SimpleNamespace(text="\n".join(lines))


def frames(scale=1.0):
    """A screen and its first frame."""
    s = FakeScreen(w=int(64 * scale), h=int(64 * scale), region=REGION, scale=(scale, scale))
    s.show()
    return s, s.latest()


def pick(read=None, before=None, now=None, covered=None, region=REGION, element=f"{SEL}#5"):
    if before is None:
        _, before = frames()
    return choose(element, read_obs=read or Read(), region=region, before=before,
                  now=now if now is not None else before, covered=covered)


# ---- the choice ----------------------------------------------------------------------------

def test_unchanged_element_with_bounds_is_clicked_at_its_centre():
    pt, why = pick()
    assert pt == (130.0, 115.0) and "unchanged" in why


def test_no_point_without_usable_bounds():
    for read, word in [
        (Read(bounds={}), "no bounds"),
        (Read(bounds={5: (120, 110, 0, 10)}), "zero size"),
        (Read(bounds={5: (120, 110, 20, 0)}), "zero size"),
        (Read(bounds={5: {"space": "macos:screen", "x": 120, "y": 110, "width": 20, "height": 10, "valid": False}}),
         "not valid"),
        (Read(bounds={5: {"space": "window", "x": 20, "y": 10, "width": 20, "height": 10, "valid": True}}),
         "not screen points"),
        (Read(bounds={5: {"space": "macos:screen", "x": 120, "y": 110}}), "incomplete"),
        (Read(extra={5: ['"states.enabled": false']}), "not enabled"),
    ]:
        pt, why = pick(read)
        assert pt is None and word in why, (why, word)
    assert pick(read=SimpleNamespace(text=TREE))[1].startswith("no details")  # a read without details
    assert choose("5", read_obs=None, region=REGION, before=None, now=None, covered=None) == \
        (None, "no tree read to take bounds from")


def test_an_element_outside_the_scoped_window_keeps_the_element_path():
    # A menu-bar item: real bounds, but not in the window the run is scoped to.
    pt, why = pick(Read(bounds={5: (10, 0, 34, 34)}))
    assert pt is None and "outside the scoped window" in why
    # Half out of the window with its centre still inside: the visible part is what is compared.
    pt, _ = pick(Read(bounds={5: (150, 110, 20, 10)}))
    assert pt == (160.0, 115.0)
    pt, why = pick(Read(bounds={5: (150, 110, 40, 10)}))  # centre x = 170 >= 164
    assert pt is None and "outside the scoped window" in why


def test_a_covered_centre_keeps_the_element_path():
    seen = []

    def covered(points):
        seen.append(points)
        return "topmost window at (130, 115) is Window(pid=9)"
    pt, why = pick(covered=covered)
    assert pt is None and "not on top" in why and seen == [[(130.0, 115.0)]]
    assert pick(covered=lambda points: None)[0] == (130.0, 115.0)


# ---- staleness -----------------------------------------------------------------------------

def test_a_change_inside_the_bounds_since_the_observation_is_stale():
    s, before = frames()
    s.pixels[12, 25, 0] = 17  # one pixel, one channel, inside x 20..40, y 10..20
    s.show()
    pt, why = pick(before=before, now=s.latest())
    assert pt is None and "changed since the observation (1 px)" in why


def test_shading_is_not_a_change_but_a_faint_change_all_over_is():
    # Measured in Calculator: a click shifts 2-3% of every key's pixels by 2 levels, a pressed
    # key up to 13 on its neighbours. Nothing moved: the coordinate is still good.
    s, before = frames()
    s.pixels[10:12, 20:30, :3] = 16  # 20 of the box's 200 px (10%), by 16 levels
    s.show()
    assert pick(before=before, now=s.latest())[0] == (130.0, 115.0)
    s.pixels[12, 20, 1] = 1  # one more pixel differs: over a tenth of the element
    s.show()
    pt, why = pick(before=before, now=s.latest())
    assert pt is None and "faintly all over" in why
    # Something fading in over the whole element, still nearly invisible.
    s, before = frames()
    s.pixels[..., :3] = 3
    s.show()
    assert pick(before=before, now=s.latest())[0] is None


def test_a_change_elsewhere_does_not_make_the_element_stale():
    s, before = frames()
    s.pixels[40:60, :] = 200  # the text field's row and below; the button's box is untouched
    s.pixels[10:20, 40:] = 90  # right next to the box (x 20..40), not in it
    s.pixels[:10, :] = 90
    s.show()
    assert pick(before=before, now=s.latest())[0] == (130.0, 115.0)
    assert pick(before=before, now=s.latest(), element=f"{SEL}#6")[0] is None  # the field itself changed


def test_staleness_uses_the_frame_scale():
    s, before = frames(scale=2.0)  # 128x128 px for 64x64 points: the box is px x 40..80, y 20..40
    s.pixels[19, 60] = 70  # the row just above the box
    s.pixels[30, 39] = 70
    s.show()
    assert pick(before=before, now=s.latest())[0] == (130.0, 115.0)
    s.pixels[39, 79] = 70  # the box's last pixel
    s.show()
    assert pick(before=before, now=s.latest())[0] is None


def test_no_frame_or_a_moved_capture_is_stale():
    s, before = frames()
    assert "no frame" in changed_inside(None, before, (120, 110, 20, 10))
    assert "no frame" in changed_inside(before, None, (120, 110, 20, 10))
    moved = FakeScreen(region=(110.0, 100.0, 64.0, 64.0))
    moved.show()
    assert "moved or was resized" in changed_inside(before, moved.latest(), (120, 110, 20, 10))
    assert changed_inside(before, before, (120, 110, 20, 10)) is None
    s.show()  # a new frame with the same pixels
    assert changed_inside(before, s.latest(), (120, 110, 20, 10)) is None


def test_element_bounds_reads_the_number_after_the_selector():
    assert element_bounds(Read(), f"{SEL}#6") == ((104.0, 140.0, 40.0, 12.0), None)
    assert element_bounds(Read(), "6")[0] == (104.0, 140.0, 40.0, 12.0)
    assert element_bounds(Read(), f"{SEL}#x")[0] is None
    # A disabled element still has bounds (the preview draws it); only the click choice refuses it.
    assert element_bounds(Read(extra={5: ['"states.enabled": false']}), "5")[0] == (120.0, 110.0, 20.0, 10.0)


# ---- through TaskRun and the executor ----------------------------------------------------------

class Computer:
    def __init__(self, read):
        self._read = read

    def app(self, ref):
        return SimpleNamespace(read=lambda view: self._read)


def make(read=None, windows=None, **kw):
    drv = FakeDriver()
    ex = Executor(drv, Rules(region=REGION, time_limit_s=30, min_confidence=0)).start()
    screen = FakeScreen(region=REGION)
    screen.show()
    scope = Scope(pid=42, name="Test", app_ref="Test", region=REGION)
    wins = windows if windows is not None else [Window(42, 1, 0, (90.0, 90.0, 100.0, 100.0))]
    scope.guard = lambda: guard_mod.WindowGuard(42, scope.region, windows=lambda: wins)
    scope.refresh = lambda: False  # the region stays fixed in tests
    tr = TaskRun(Computer(read or Read()), ex, screen, scope, None, None, lambda a, w: True,
                 settle_quiet_s=0.01, log=lambda *a, **k: None, **kw)
    return tr, drv, ex, screen, wins


def el(tr, n):
    return tr.obs.element_id(str(n))


def test_element_click_goes_out_as_a_point_click_and_says_so():
    tr, drv, ex, _, _ = make()
    tr.observe()
    out = tr.execute(Action("click", element=el(tr, 5), reason="ok"))
    assert out["ok"] and drv.calls == [("click", (130.0, 115.0))]
    assert out["click"]["path"] == "point" and out["click"]["point"] == [130.0, 115.0]
    out = tr.execute(Action("double_click", element=el(tr, 5), reason="open"))
    assert drv.calls[-1] == ("double_click", (130.0, 115.0)) and out["click"]["path"] == "point"


def test_typing_and_keys_keep_the_element():
    tr, drv, ex, _, _ = make()
    tr.observe()
    out = tr.execute(Action("type", element=el(tr, 6), text="Ada", reason="name"))
    assert drv.calls == [("element_type", (f"{SEL}#6", "Ada"))] and "click" not in out
    out = tr.execute(Action("key", element=el(tr, 6), text="tab", reason="next"))
    assert drv.calls[-1][0] == "element_key" and "click" not in out


def test_a_stale_element_is_clicked_through_the_element_with_the_reason_recorded():
    tr, drv, ex, screen, _ = make()
    tr.observe()
    screen.pixels[10:20, 20:40] = 255  # the button's own pixels change after the observation
    screen.show()
    out = tr.execute(Action("click", element=el(tr, 5), reason="ok"))
    assert out["ok"] and drv.calls == [("element_click", (f"{SEL}#5", 1))]
    assert out["click"]["path"] == "element" and "changed since the observation" in out["click"]["why"]
    # A new observation makes the coordinate good again.
    tr.observe()
    assert tr.execute(Action("click", element=el(tr, 5), reason="ok"))["click"]["path"] == "point"
    assert drv.calls[-1] == ("click", (130.0, 115.0))


def test_a_change_during_the_tree_read_is_stale():
    """The bounds are compared against the frame from just before the read, so a screen that
    moved while the tree was being read never passes as unchanged."""
    read = Read()
    tr, drv, ex, screen, _ = make(read)

    class MovingComputer:
        def app(self, ref):
            def do_read(view):
                screen.pixels[10:20, 20:40] = 99
                screen.show()
                return read
            return SimpleNamespace(read=do_read)
    tr.computer = MovingComputer()
    tr.observe()
    out = tr.execute(Action("click", element=el(tr, 5), reason="ok"))
    assert drv.calls == [("element_click", (f"{SEL}#5", 1))] and out["click"]["path"] == "element"


def test_fallbacks_reach_the_element_action():
    for read, word in [(Read(bounds={6: BOUNDS[6]}), "no bounds"),
                       (Read(bounds={5: (120, 110, 0, 0)}), "zero size"),
                       (Read(bounds={5: (10, 0, 34, 34)}), "outside the scoped window"),
                       (SimpleNamespace(text=TREE), "no details")]:
        tr, drv, ex, _, _ = make(read)
        tr.observe()
        out = tr.execute(Action("click", element=el(tr, 5), reason="ok"))
        assert drv.calls == [("element_click", (f"{SEL}#5", 1))], word
        assert out["click"]["path"] == "element" and word in out["click"]["why"]
        assert ex.running  # a fallback is not a violation: the run goes on


def test_a_window_over_the_centre_falls_back_and_never_clicks_the_point():
    tr, drv, ex, _, wins = make()
    tr.observe()
    wins.insert(0, Window(9, 3, 3, (125.0, 110.0, 10.0, 10.0)))  # a small panel over the button only
    out = tr.execute(Action("click", element=el(tr, 5), reason="ok"))
    assert out["click"]["path"] == "element" and "not on top" in out["click"]["why"]
    assert drv.calls == [("element_click", (f"{SEL}#5", 1))] and ex.running


def test_point_clicks_can_be_switched_off():
    tr, drv, ex, _, _ = make(point_clicks=False)
    tr.observe()
    out = tr.execute(Action("click", element=el(tr, 5), reason="ok"))
    assert drv.calls == [("element_click", (f"{SEL}#5", 1))] and "click" not in out


def test_the_plan_transcript_records_the_path_of_every_element_click(tmp_path):
    tr, drv, ex, screen, _ = make()

    def plan(task, obs, history, note=""):
        steps = [PlanStep(Action("click", element=obs.element_id("5"), reason="a"), Expect("none")),
                 PlanStep(Action("type", element=obs.element_id("6"), text="Ada", reason="b"), Expect("none")),
                 PlanStep(Action("click", element=obs.element_id("5"), reason="c"), Expect("none")),
                 PlanStep(Action("done", text="ok", reason="d"), Expect("none"))]
        return PlanDecision(steps, latency_ms=1.0)

    def execute(a):
        out = tr.execute(a)
        if a.kind == "type":  # typing repaints the button: the plan's second click must not use the old point
            screen.pixels[10:20, 20:40] = 180
            screen.show()
        return out
    path = tmp_path / "t.jsonl"
    r = PlanRunner(observe=tr.observe, plan=plan, execute=execute, stream=screen, stopped=tr.should_stop,
                   log=lambda *a, **k: None).run("t", transcript=path)
    assert r.status == "done"
    assert [c[0] for c in drv.calls] == ["click", "element_type", "element_click"]
    steps = [json.loads(line) for line in path.read_text().splitlines() if '"event": "step"' in line]
    assert [s.get("click", {}).get("path") for s in steps] == ["point", None, "element", None]
    assert steps[0]["click"]["point"] == [130.0, 115.0] and "changed" in steps[2]["click"]["why"]
