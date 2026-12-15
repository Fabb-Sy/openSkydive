"""LIVE: every Action kind once through Executor.execute and the real CUA driver, verified by the
actions page's own record of trusted DOM events. Real input goes only into the test window.

    OPENSKYDIVE_AX_READ_DIR=<dir with _ax_read.abi3.so> python tests/executor/live_actions.py [--care]

``--care`` runs the two user-assisted checks instead: the user presses Esc while long text is
being typed, then moves the mouse while the box is dragged back and forth. Hands off the mouse
and keyboard otherwise: any user input stops the run (that is the point of the input tap).
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from actions_page import Page  # noqa: E402

from openskydive.actions import Action  # noqa: E402
from openskydive.executor import Executor, Rules, guard  # noqa: E402
from openskydive.executor.driver import CuaDriver  # noqa: E402
from openskydive.loop.guard import WindowGuard  # noqa: E402


def setup(page: Page, driver: CuaDriver, time_limit_s: float):
    rules = Rules(region=page.region, time_limit_s=time_limit_s)
    wg = WindowGuard(page.pid, page.region)
    ex = Executor(driver, rules, place_check=lambda pts: wg.check(pts))
    watch = guard(ex, {"record": True})
    watch.start()
    return ex, watch


def element_ids(driver: CuaDriver) -> dict[str, str]:
    """Read the test window's tree through the executor's driver session; Action.element ids."""
    c = driver.computer
    cat = c.list_windows(app_name="Google Chrome")
    mine = [w for w in cat.windows if w.app_is_foreground]
    app = c.app(mine[0].app_id)
    text = app.read(view="tree", window=mine[0].window_ref).text
    selector = re.search(r"computer\.app\('([^']+)'\)", text).group(1)
    num = lambda label: re.search(rf"^\s*(\d+) [^\n]*{label}", text, re.M).group(1)  # noqa: E731
    return {"btn": f"{selector}#{num('button Record button')}", "field": f"{selector}#{num('Entry field')}",
            "list": f"{selector}#{num('container Scrollable list')}"}


def run_all() -> int:
    page = Page()
    rows, ok_all = [], True
    try:
        with CuaDriver() as driver:
            ex, watch = setup(page, driver, 120)
            ex.start()
            P = page.point
            ids = element_ids(driver)

            def step(label, action, check):
                nonlocal ok_all
                m = page.mark()
                r = ex.execute(action, ex.epoch)
                evs = page.since(m, 0.6)
                good = r.ok and check(evs)
                ok_all &= good
                rows.append((label, r.status, round(r.ms, 1), good))
                print(f"{label:28s} {r.status:8s} {r.ms:8.1f} ms  verified={good}  {r.message}"
                      f"  events={[e['type'] for e in evs][:8]}", flush=True)
                if not good:
                    print("   detail:", [{k: e.get(k) for k in ("type", "id", "sx", "sy", "scrollTop")} for e in evs])
                if not ex.running:
                    raise SystemExit(f"run stopped: {ex.report}")

            types = lambda evs: [e["type"] for e in evs]  # noqa: E731
            step("click @point", Action("click", point=P("btn")), lambda evs: ("click", "btn") in [(e["type"], e["id"]) for e in evs])
            step("double_click @point", Action("double_click", point=P("btn")), lambda evs: "dblclick" in types(evs))
            step("click @point (field)", Action("click", point=P("field")), lambda evs: "click" in types(evs))
            step("type", Action("type", text="hello skydive 123"),
                 lambda evs: evs and evs[-1]["value"] == "hello skydive 123" and "keydown" in types(evs))
            step("key Left", Action("key", text="left"), lambda evs: any(e["type"] == "keydown" and e["key"] == "ArrowLeft" for e in evs))
            step("key cmd+a", Action("key", text="cmd+a"), lambda evs: any(e["type"] == "keydown" and e["key"] == "a" for e in evs))
            step("scroll @point", Action("scroll", point=P("list"), dy=10),
                 lambda evs: "wheel" in types(evs) and any(e.get("scrollTop", 0) > 0 for e in evs))
            print("   list scroll:", [(e["type"], e.get("scrollTop")) for e in page.since(0, 0) if e["type"] == "scroll"][-1:])
            x0, y0 = P("box")
            step("drag", Action("drag", point=(x0, y0), to_point=(x0 + 150, y0 + 60)),
                 lambda evs: any(e["type"] == "pointerup" and e["left"] >= 100 for e in evs))
            step("wait 0.3 s", Action("wait", seconds=0.3), lambda evs: True)
            step("click @element", Action("click", element=ids["btn"]), lambda evs: ("click", "btn") in [(e["type"], e["id"]) for e in evs])
            step("double_click @element", Action("double_click", element=ids["btn"]), lambda evs: "dblclick" in types(evs))
            step("type @element", Action("type", element=ids["field"], text="via element"),
                 lambda evs: evs and "via element" in evs[-1]["value"])
            step("key @element", Action("key", element=ids["field"], text="End"),
                 lambda evs: any(e["type"] == "keydown" and e["key"] == "End" for e in evs))
            r = ex.execute(Action("scroll", element=ids["list"], dy=-10), ex.epoch)
            print("scroll @element ->", r.status, r.message, flush=True)  # refused by design
            r = ex.execute(Action("done", text="all kinds"), ex.epoch)
            print("done ->", r.status, flush=True)
            own = sum(1 for c, _ in watch.events if c == "own")
            user = [(e.name, e.pid) for c, e in watch.events if c == "user"]
            print(f"input tap: {own} own events, user events: {user}")
            ex.stop()
            watch.close()
    finally:
        page.close()
    print(json.dumps(rows))
    return 0 if ok_all else 1


def run_care() -> int:
    page = Page()
    try:
        with CuaDriver() as driver:
            ex, watch = setup(page, driver, 90)
            ex.start()
            ex.execute(Action("click", point=page.point("field")), ex.epoch)
            print("PHASE 1: typing; press Esc once", flush=True)
            t0 = time.time()
            text = "the quick brown fox jumps over the lazy dog "
            while ex.running and time.time() - t0 < 40:
                r = ex.execute(Action("type", text=text), ex.epoch)
                if r.status != "ok":
                    break
            rep = ex.report
            print("phase 1:", r.status, r.message, "report:", rep and (rep.reason, rep.detail), flush=True)
            if rep is not None and rep.trigger_ns:
                print(f"  Esc event -> stopped: {(rep.stopped_ns - rep.trigger_ns) / 1e6:.1f} ms", flush=True)
            esc_ok = rep is not None and rep.reason == "user_input" and "key=53" in (rep.detail or "")
            time.sleep(3)
            ex.start()
            print("PHASE 2: dragging; move the mouse", flush=True)
            x0, y0 = page.point("box")
            t0, back = time.time(), False
            while ex.running and time.time() - t0 < 40:
                a, b = ((x0 + 150, y0 + 40), (x0, y0)) if back else ((x0, y0), (x0 + 150, y0 + 40))
                r = ex.execute(Action("drag", point=a, to_point=b), ex.epoch)
                back = not back
                if r.status != "ok":
                    break
            rep = ex.report
            print("phase 2:", r.status, r.message, "report:", rep and (rep.reason, rep.detail), flush=True)
            if rep is not None and rep.trigger_ns:
                print(f"  mouse event -> stopped: {(rep.stopped_ns - rep.trigger_ns) / 1e6:.1f} ms", flush=True)
            drag_ok = rep is not None and rep.reason == "user_input" and "key" not in (rep.detail or "")
            ex.stop()
            watch.close()
            own = sum(1 for c, _ in watch.events if c == "own")
            users = [(e.name, e.pid, e.key) for c, e in watch.events if c == "user"]
            print(f"input tap: {own} own events; user events (first 5): {users[:5]}")
            print(json.dumps({"esc_stop": esc_ok, "drag_stop": drag_ok}))
            return 0 if esc_ok and drag_ok else 1
    finally:
        page.close()


if __name__ == "__main__":
    sys.exit(run_care() if "--care" in sys.argv else run_all())
