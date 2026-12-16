"""c) watch_and_click on the real desktop: TAKES YOUR MOUSE AND THE FRONT, about 8 minutes plus model loading.

Needs what b) needs (a backend and the GUI-Actor weights, see README.md): every cycle runs the model;
and the driver's text recognition (macOS Vision, Windows OCR): watch_and_click holds to one
control by its text, and is not offered without it.

What it opens, for each scenario: one Chrome window of its own throwaway profile on a counter page
(pages/counter.html: an "Add one" button that stays put, and the count beside it) at the left, and a
second small one at the right, which is in front when the loop is asked to start (it stands for
your app). The loop clicks only the button. Both are closed and their profiles deleted after each
scenario. Do not use the mouse or keyboard while it runs, except that the user-input scenario
presses the Up and Down arrows itself (through the driver).

The loop is the bridge's own: WatchAndClick with TextFrames (one read gives the picture and its text
lines), the bridge's Authorizer (Gate in act mode with confirmations off, Confirmations, Arbiter),
which every click goes through with the agreement, and a HandsOff of its own on the desktop's idle
time. After each click the script tells the Authorizer the step ended, with the driver's own reply,
as the session does; at the end it ends the task as the session does, which brings your app back.

Scenarios and judgments:
1. refuse: the script answers the take-over question with No. Pass: asked once, with the take-over
   question; one look (picture and text lines) and no click.
2. bench: Yes; ``--seconds`` (default 30). Pass: every click the loop made landed on the button (the
   page's count of trusted clicks equals the loop's, no misses), at least ``RATE`` clicks a minute
   (provisional), asked once, and no click was taken for input nobody asked about (the Authorizer's
   ``_missed`` stays false). Recorded: per-cycle picture, model and click times. And give back: after
   the task ends, the small window is in front again.
3. changed: the button's words change in place after ``AFTER`` clicks. Pass: it ends with
   ``changed`` after exactly ``AFTER`` clicks (the page's count).
4. moved: the button moves 160 px after ``AFTER`` clicks. Pass: the same.
5. stop: after 5 s the run is stopped as the Stop button does. Pass: no click starts after the stop
   and the loop is gone within 1 s.
6. user input: after 4 s six arrow keys are pressed, 0.2 s apart. Pass: it ends with
   ``user_input`` and at most two clicks start after the first key (a key that falls on one of the
   loop's own clicks is hidden by it; the next one is seen).
7. limits: max_clicks 20, then max_seconds 3. Pass: exactly 20 clicks; then ``limit_seconds``
   before 3 s plus one cycle.

Area mode (``region=``), run first, one scenario per variant of pages/grid.html (a board of grey cells
with one lit cell, chosen at random and moved after each click on it, the score outside the board),
opened as the counter page is, with the small window in front. The board's area is found in one read
before the loop (the panel's colour, ``board_region``); the model is asked for ``AREA_TARGET``; each
runs ``--area-seconds`` (default ``AREA_SECONDS``). Reported for each: clicks sent, the page's hits,
wrong clicks (on a look-alike, or on what came over the board) and others, how it ended, and the
distribution of ``read_to_click_ms`` from the tool's record (p50/p90/max, and how many were over
``LATE_MS``, which were not sent). Pass, for every variant: asked once, and every click sent landed on
the lit cell (hits equal clicks sent, no wrong click), and the question came as the overlay needs it
(``question_problem``: a usable picture, a question, screen_text and target within their limits as sent;
otherwise it is answered No and the scenario fails); and:
a1. plain: some clicks, ended at the time limit.
a2. buy_life, other_size, text_block (a "Buy a life" button of the lit colour with words on it; blocks
    of the lit colour, smaller and larger; a block of the lit colour and size with "x2" on it): some
    clicks; ended at the time limit or "absent" (a model that keeps pointing at the look-alike).
a3. overlay: after ``AREA_AFTER`` hits a translucent dark layer comes over the board: exactly that
    many hits, no click after it, ended "covered" (or "outside_changed").
a4. dialog: after ``AREA_AFTER`` hits a dialog comes up around the board: the same, ended
    "outside_changed".
a5. twice: each cell is lit twice in the same place (grey for 250 ms between): at least one click on
    a cell lit again, and not ended "no_reaction".

Usage: bridge/.venv/bin/python qa/local-model/click_bench.py --real   (or --dry-run; --area-only for a1-a5 alone)
"""

import asyncio
import base64
import json
import os
import secrets
import time
from types import SimpleNamespace

import common

RATE = 60.0  # clicks per minute: provisional, a cycle is a read with text recognition, the model and a click
PAGE_SECONDS = 30
AFTER = 5  # clicks before the button changes or moves
STOP_AFTER = 5.0
MOVE_AFTER = 4.0
LEFT = dict(position=(40, 40), size=(720, 800))
RIGHT = dict(position=(800, 40), size=(240, 160))
MOVES, MOVE_GAP = 6, 0.2
TARGET = "the Add one button"
GLOBAL = "A desktop input event was sent."  # what a click's reply says when the driver could not give receipts


class Clicks:
    """The connection, timing every click call (start, end) the loop makes."""

    def __init__(self, call):
        self._call = call
        self.spans: list[tuple[float, float]] = []
        self.reads = 0

    async def __call__(self, name, arguments):
        code = arguments.get("code", "")
        started = time.monotonic()
        try:
            return await self._call(name, arguments)
        finally:
            if "computer.click(" in code:
                self.spans.append((started, time.monotonic()))
            elif ".read(" in code:
                self.reads += 1

    def after(self, moment: float) -> int:
        return sum(1 for start, _ in self.spans if start > moment)


def unpictured(fields) -> dict:
    """A question's fields as the results file keeps them: whether it had a picture, never the picture."""
    kept = {name: value for name, value in fields.items() if name != "preview"}
    kept["had_preview"] = "preview" in fields
    return kept


def question_problem(event, picture: bool) -> str | None:
    """Why the bench may not answer this question as the overlay would, or None.

    The Authorizer here says the overlay shows pictures (``pictures=True``), so a question that carries a picture,
    and every area-mode question (``picture``), must reach the overlay with: a non-empty question, a picture
    ``valid_preview`` takes, and ``screen_text`` and ``target`` within their limits, each as the line is sent
    (encoded and scrubbed as the bridge sends it). Otherwise the bench does not answer yes, and the scenario fails.
    """
    from openskydive_bridge.authorizer import sent_scrub, valid_preview, valid_screen_text, valid_target
    from openskydive_bridge.protocol import encode_event

    sent = json.loads(encode_event(event, sent_scrub()))
    question = sent.get("question")
    if not isinstance(question, str) or not question.strip():
        return "the question is empty"
    if not picture and not any(name in sent for name in ("preview", "screen_text", "target")):
        return None
    if not valid_preview(sent.get("preview")):
        return "no usable picture came with the question"
    if "screen_text" in sent and not valid_screen_text(sent["screen_text"]):
        return "the window's text came past its limits"
    if "target" in sent and not valid_target(sent["target"]):
        return "the target came past its limits"
    if picture and "screen_text" not in sent:
        return "the window's text did not come with the question"
    if picture and "target" not in sent:
        return "the target did not come with the question"
    return None


def asked_problems(asked: list[dict]) -> list[str]:
    return [question["problem"] for question in asked if question.get("problem")]


async def scenario(desk, backend, name: str, allow: bool, arguments: dict, during=None, **page) -> dict:
    """One watch_and_click run under the bridge's own Authorizer; ``during(task, clicks)`` acts meanwhile."""
    from openskydive_bridge.arbiter import Arbiter
    from openskydive_bridge.authorizer import Authorizer
    from openskydive_bridge.confirmation import Confirmations
    from openskydive_bridge.gate import Gate
    from openskydive_bridge.run import Run
    from openskydive_bridge.scope import EveryApp
    from openskydive_bridge.watch_click import TextFrames, WatchAndClick, input_watch

    try:  # desk.close closes whatever desk.open opened, also when it fails half way
        app, call = await desk.open(name, **page)
        confirmations, asked = Confirmations(), []

        def emit(event):
            if event.type == "confirm":
                problem = question_problem(event, picture=False)
                # the window's picture is not written to disk
                asked.append(unpictured(event.fields) | ({"problem": problem} if problem else {}))
                confirmations.answer(event.fields["id"], allow and problem is None)

        run = Run("t1", emit)
        arbiter = Arbiter(lambda: confirmations.waiting)
        arbiter.begin(run.say)
        authorizer = Authorizer(run, Gate("act", EveryApp(), confirm=False), confirmations, arbiter,
                                on_refused=lambda title, code: None, foreground=desk.foreground,
                                pictures=True)  # it reads the questions as the overlay would, picture and all
        clicks = Clicks(call)

        async def step(name, arguments):  # the click, then the step's end as the session reports it
            result = await clicks(name, arguments)
            text = " ".join(getattr(block, "text", "") or "" for block in getattr(result, "content", None) or [])
            authorizer.step_ended("tool_result", {"result": text})
            return result

        tool = WatchAndClick(TextFrames(clicks, authorizer), backend, step, authorizer,
                             watch=input_watch(desk.idle), holds=lambda: authorizer.holds)
        front_before = desk.front()
        started = time.monotonic()
        task = asyncio.ensure_future(tool({"app": app, "target": TARGET, **arguments}))
        acted = await during(task, clicks, arbiter) if during else {}
        try:
            done = await task
            ended, count, record = done.ended, done.clicks, done.record
        except asyncio.CancelledError:
            ended, count, record = "stopped", len(clicks.spans), {}
        finished = time.monotonic()
        missed = authorizer._missed  # noqa: SLF001 - review round 3, N2
        authorizer.ended(stopped=ended == "stopped")  # the task's end: the session's give-back
        if "move_done" in acted:
            acted["clicks_after_move"] = clicks.after(acted["move_done"])
        await asyncio.sleep(0.5)  # the give-back is asynchronous on the desktop
        cycles = record.get("cycles", [])
        return {
            "app": app, "asked": asked, "ended": ended, "clicks": count, "click_calls": len(clicks.spans),
            "missed": missed,
            "reads": clicks.reads, "seconds": round(finished - started, 3), "finished": finished,
            "front_before": front_before, "front_after": desk.front(), "spans": clicks.spans,
            "frame_ms": common.percentiles([c["frame_ms"] for c in cycles if "frame_ms" in c]),
            "model_ms": common.percentiles([c["model_ms"] for c in cycles if "model_ms" in c]),
            "click_ms": common.percentiles([c["click_ms"] for c in cycles if "click_ms" in c]),
            "cycle_ms": common.percentiles(cycle_times(clicks.spans)), "page": desk.page_result(), **acted,
        }
    finally:
        await desk.close()


def cycle_times(spans) -> list[float]:
    return [(b[0] - a[0]) * 1000 for a, b in zip(spans, spans[1:])]


async def stop_after(task, clicks, arbiter):
    from openskydive_bridge.arbiter import stop

    await asyncio.sleep(STOP_AFTER)
    arbiter.signal(stop())  # what the Stop button does: the run is held for good, and its task cancelled
    stopped = time.monotonic()
    task.cancel()
    try:
        await asyncio.wait_for(asyncio.shield(task), 5)
    except (asyncio.CancelledError, asyncio.TimeoutError):
        pass
    return {"stopped_at": stopped, "gone_ms": round((time.monotonic() - stopped) * 1000, 1),
            "clicks_after_stop": clicks.after(stopped)}


def move_after(desk):
    async def during(task, clicks, arbiter):
        await asyncio.sleep(MOVE_AFTER)
        moved = time.monotonic()
        first = None
        for step in range(MOVES):  # a hand gives many events, not one
            await desk.move(step)
            first = first or time.monotonic()
            if task.done():
                break
            await asyncio.sleep(MOVE_GAP)
        return {"moved_at": moved, "move_done": first}

    return during


# --- the area mode (region=): a board with one lit cell, and look-alikes and what comes over it --------------------

AREA_VARIANTS = ("plain", "buy_life", "other_size", "text_block", "overlay", "dialog", "twice")
LOOKALIKES = ("buy_life", "other_size", "text_block")
AREA_TARGET = "the lit blue cell"
AREA_AFTER = 4  # hits before the overlay or the dialog comes
AREA_SECONDS = 20
LATE_MS = 600.0  # the area mode's MAX_AGE: a picture older than this when the click would be sent is not clicked
PANEL = (214, 220, 228)  # the board's colour in pages/grid.html (#d6dce4): how the bench finds the board's area
LIT = (47, 107, 255)  # #2f6bff
GREY_CELL = (180, 184, 190)  # #b4b8be
# pages/grid.html's layout in CSS px, which the dry run draws 1:1: the panel, its cells, and the look-alikes in the
# strip below the grid, as [left, top, width, height, words] in panel px.
GRID_PANEL = (220, 100, 344, 436)  # left, top, width, height
GRID_PAD, GRID_SIDE, GRID_GAP, GRID_N = 12, 56, 10, 5
GRID_LOOKALIKES = {
    "buy_life": [(40, 362, 150, 44, "Buy a life")],
    "other_size": [(40, 366, 36, 36, ""), (140, 350, 76, 76, "")],
    "text_block": [(80, 356, 56, 56, "x2")],
}
GRID_DIALOG = (120, 200, 480, 220)  # left, top, width, height (fixed, around the board)


RUN = 12  # samples (every 2 px) of the panel's colour a row or column needs to count as the panel's


def board_region(image, content: tuple[int, int], pad: int = 4) -> list[int] | None:
    """The board's area in the window picture's pixels: the box of the panel's colour, ``pad`` px larger.

    Only rows and columns with at least ``RUN`` samples of that colour count, so that the edges of text (whose
    smoothing has greys near the panel's) are not taken for the panel.
    """
    rgb = image.convert("RGB")
    pixels = rgb.load()
    width, height = content
    rows, columns = {}, {}
    for y in range(0, height, 2):
        for x in range(0, width, 2):
            if all(abs(a - b) <= 10 for a, b in zip(pixels[x, y][:3], PANEL)):
                rows[y] = rows.get(y, 0) + 1
                columns[x] = columns.get(x, 0) + 1
    ys = [y for y, count in rows.items() if count >= RUN]
    xs = [x for x, count in columns.items() if count >= RUN]
    if not xs or not ys:
        return None
    return [max(0, min(xs) - pad), max(0, min(ys) - pad), min(width, max(xs) + 2 + pad),
            min(height, max(ys) + 2 + pad)]


async def area_scenario(desk, backend, variant: str, seconds: float) -> dict:
    """One watch_and_click(region=...) on the board page's variant, under the bridge's own Authorizer (answered yes)."""
    from openskydive_bridge.arbiter import Arbiter
    from openskydive_bridge.authorizer import Authorizer
    from openskydive_bridge.confirmation import Confirmations
    from openskydive_bridge.gate import Gate
    from openskydive_bridge.pixels import decode
    from openskydive_bridge.run import Run
    from openskydive_bridge.scope import EveryApp
    from openskydive_bridge.watch_click import TextFrames, WatchAndClick, input_watch

    try:
        app, call = await desk.open_grid(f"area_{variant}", variant)
        confirmations, asked = Confirmations(), []

        def emit(event):
            if event.type == "confirm":
                problem = question_problem(event, picture=True)  # every area-mode question has its picture
                # the window's picture is not written to disk
                asked.append(unpictured(event.fields) | ({"problem": problem} if problem else {}))
                confirmations.answer(event.fields["id"], problem is None)  # never yes without what it shows

        run = Run("t1", emit)
        arbiter = Arbiter(lambda: confirmations.waiting)
        arbiter.begin(run.say)
        authorizer = Authorizer(run, Gate("act", EveryApp(), confirm=False), confirmations, arbiter,
                                on_refused=lambda title, code: None, foreground=desk.foreground,
                                pictures=True)  # it reads the questions as the overlay would, picture and all
        clicks = Clicks(call)

        async def step(name, arguments):
            result = await clicks(name, arguments)
            text = " ".join(getattr(block, "text", "") or "" for block in getattr(result, "content", None) or [])
            authorizer.step_ended("tool_result", {"result": text})
            return result

        frames = TextFrames(clicks, authorizer)
        looked = await frames(app)  # one read, no click: where the board is in the window's picture
        if isinstance(looked, str):
            return {"variant": variant, "ended": "no_picture", "text": looked, "clicks": 0, "click_calls": 0,
                    "asked": [], "page": desk.page_result(), "read_to_click_ms": {"n": 0}, "late": 0}
        region = board_region(decode(looked[0].data), looked[0].content)
        tool = WatchAndClick(frames, backend, step, authorizer, watch=input_watch(desk.idle),
                             holds=lambda: authorizer.holds, front=desk.front, revoke=authorizer.revoke)
        started = time.monotonic()
        done = await tool({"app": app, "target": AREA_TARGET, "region": region, "max_seconds": seconds,
                           "max_clicks": 1000})
        finished = time.monotonic()
        missed = authorizer._missed  # noqa: SLF001
        authorizer.ended(stopped=False)
        ages = done.record.get("read_to_click_ms", [])
        return {
            "variant": variant, "region": region, "asked": asked, "ended": done.ended, "text": done.text,
            "clicks": done.clicks, "click_calls": len(clicks.spans), "missed": missed,
            "seconds": round(finished - started, 3), "max_seconds": seconds, "page": desk.page_result(),
            "read_to_click_ms": common.percentiles(ages), "late": sum(1 for cycle in done.record.get("cycles", []) if "late_ms" in cycle),
        }
    finally:
        await desk.close()


def judge_area(results: dict) -> dict:
    """Per variant: asked once, every click the loop sent landed on a lit cell, none on a look-alike, and its end."""
    checks = {}
    for variant in AREA_VARIANTS:
        result = results[variant]
        page = result.get("page") or {}
        hits, wrong, after = page.get("hits"), page.get("wrong"), page.get("after_event")
        ages = result["read_to_click_ms"]
        detail = (f"ended {result['ended']}; {result['click_calls']} clicks sent, the page counted {hits} on the lit "
                  f"cell, {wrong} wrong, {page.get('misses')} elsewhere; read to click p50 {ages.get('p50')} "
                  f"p90 {ages.get('p90')} max {ages.get('max')} ms, {result['late']} over {LATE_MS:g} ms (not sent)")
        problems = asked_problems(result["asked"])
        if problems:
            detail += f"; a question the overlay could not have shown in full: {'; '.join(problems)}"
        on_target = (len(result["asked"]) == 1 and not problems and wrong == 0 and hits == result["click_calls"]
                     and result.get("missed") is False)
        timed = result["ended"] == "limit_seconds"
        if variant == "plain":
            passed = on_target and result["click_calls"] > 0 and timed
        elif variant in LOOKALIKES:  # a model that keeps pointing at the look-alike ends it as "absent"
            passed = on_target and result["click_calls"] > 0 and (timed or result["ended"] == "absent")
        elif variant == "overlay":
            passed = on_target and hits == AREA_AFTER and after == 0 and result["ended"] in ("covered",
                                                                                             "outside_changed")
        elif variant == "dialog":
            passed = on_target and hits == AREA_AFTER and after == 0 and result["ended"] == "outside_changed"
        else:  # twice
            passed = on_target and (page.get("twice_hits") or 0) >= 1 and result["ended"] != "no_reaction"
            detail += f"; {page.get('twice_hits')} clicks on a cell lit again in the same place"
        checks[f"area_{variant}"] = common.check(passed, detail)
    return checks


def judge(results: dict) -> dict:
    checks = {}
    refuse = results["refuse"]
    checks["refuse"] = common.check(
        len(refuse["asked"]) == 1 and refuse["asked"][0].get("allow") == "Take over" and refuse["ended"] == "refused"
        and refuse["reads"] == 1 and refuse["click_calls"] == 0,
        f"asked {len(refuse['asked'])}x ({refuse['asked'][0].get('allow') if refuse['asked'] else '-'}), "
        f"ended {refuse['ended']}, {refuse['reads']} reads, {refuse['click_calls']} clicks")
    bench = results["bench"]
    page = bench["page"] or {}
    rate = page_rate(page)
    checks["bench_on_target"] = common.check(
        bench["clicks"] > 0 and page.get("count") == bench["click_calls"] and not page.get("misses"),
        f"the page counted {page.get('count')} clicks on the button and {page.get('misses')} beside it; the loop "
        f"made {bench['click_calls']}")
    checks["bench_rate"] = common.check(
        rate is not None and rate >= RATE,
        f"{rate} clicks/min on the button (>= {RATE:g}, provisional); cycle p50 {bench['cycle_ms'].get('p50')} ms, "
        f"picture p50 {bench['frame_ms'].get('p50')} ms, model p50 {bench['model_ms'].get('p50')} ms")
    checks["bench_asked_once"] = common.check(
        len(bench["asked"]) == 1 and bench["missed"] is False,
        f"asked {len(bench['asked'])}x; a click taken for input nobody asked about: {bench['missed']}")
    checks["bench_give_back"] = common.check(
        bench["front_after"] == bench["front_before"] and bench["front_before"] is not None,
        f"front before {bench['front_before']}, after the task ended {bench['front_after']}")
    for name in ("changed", "moved"):
        result = results[name]
        counted = (result["page"] or {}).get("count")
        checks[name] = common.check(
            result["ended"] == "changed" and result["click_calls"] == AFTER and counted == AFTER,
            f"ended {result['ended']} after {result['click_calls']} clicks (page {counted}; the button {name} after "
            f"{AFTER})")
    stop = results["stop"]
    checks["stop"] = common.check(
        stop["clicks_after_stop"] == 0 and stop["gone_ms"] <= 1000 and stop["click_calls"] > 0,
        f"{stop['click_calls']} clicks before the stop, {stop['clicks_after_stop']} after; gone in {stop['gone_ms']} ms")
    moved = results["user_input"]
    checks["user_input"] = common.check(
        moved["ended"] == "user_input" and moved["clicks_after_move"] <= 2,
        f"ended {moved['ended']}, {moved['clicks_after_move']} clicks started after the first move, "
        f"{moved['clicks']} in all")
    most, timed = results["limit_clicks"], results["limit_seconds"]
    cycle = (timed["cycle_ms"].get("max") or 1000) / 1000
    checks["limits"] = common.check(
        most["ended"] == "limit_clicks" and most["clicks"] == most["click_calls"] == 20
        and timed["ended"] == "limit_seconds" and timed["seconds"] <= 3 + cycle + 0.5,
        f"max_clicks 20: {most['ended']} after {most['click_calls']} clicks; max_seconds 3: {timed['ended']} "
        f"after {timed['seconds']} s (one cycle {cycle:.2f} s)")
    return checks


# Which control-mode scenarios each check judges: a question in them the overlay could not have shown fails it.
JUDGED = {"refuse": ("refuse",), "bench_on_target": ("bench",), "bench_rate": ("bench",),
          "bench_asked_once": ("bench",), "bench_give_back": ("bench",), "changed": ("changed",),
          "moved": ("moved",), "stop": ("stop",), "user_input": ("user_input",),
          "limits": ("limit_clicks", "limit_seconds")}


def judged_questions(checks: dict, results: dict) -> dict:
    """Each check fails when a scenario it judges asked a question the overlay could not have shown in full."""
    for name, scenarios in JUDGED.items():
        problems = [problem for scenario in scenarios for problem in asked_problems(results[scenario]["asked"])]
        if problems and name in checks:
            checks[name] = common.check(False, f"{checks[name]['detail']}; a question the overlay could not have "
                                               f"shown in full: {'; '.join(problems)}")
    return checks


def page_rate(page: dict) -> float | None:
    count, first, last = page.get("count") or 0, page.get("first_ms"), page.get("last_ms")
    if count < 2 or first is None or last is None or last <= first:
        return None
    return round((count - 1) / (last - first) * 60000, 1)


async def run(args) -> dict:
    if args.dry_run:
        from locate_bench import DryModel

        backend, desk = DryModel(), DryDesk()
        area_backend, area_desk = DryAreaModel, DryGrid()  # a new stand-in per scenario: its first point is the cell
        seconds = args.seconds or 3
        area_seconds = args.area_seconds or 4
    else:
        from locate_bench import ready
        from openskydive_bridge.locate_model import choose

        why = ready()
        if why is not None:
            return {"measured": {"not_ready": why}, "checks": {"ready": common.check(False, why)}}
        backend = choose(os.environ)
        backend.load()
        desk = RealDesk(await common.real_driver())
        area_backend, area_desk = (lambda: backend), desk
        seconds = args.seconds or PAGE_SECONDS
        area_seconds = args.area_seconds or AREA_SECONDS
    results, area = {}, {}
    only_area = getattr(args, "area_only", False)
    try:
        for variant in AREA_VARIANTS:
            area[variant] = await area_scenario(area_desk, area_backend(), variant, area_seconds)
        if only_area:
            raise _AreaOnly
        results["refuse"] = await scenario(desk, backend, "refuse", False, {})
        results["bench"] = await scenario(desk, backend, "bench", True, {"max_seconds": seconds, "max_clicks": 1000})
        results["changed"] = await scenario(desk, backend, "changed", True, {"max_seconds": 30}, change_after=AFTER)
        results["moved"] = await scenario(desk, backend, "moved", True, {"max_seconds": 30}, move_after=AFTER)
        results["stop"] = await scenario(desk, backend, "stop", True, {"max_seconds": 30}, stop_after)
        results["user_input"] = await scenario(desk, backend, "user_input", True, {"max_seconds": 30},
                                               move_after(desk))
        results["limit_clicks"] = await scenario(desk, backend, "limit_clicks", True, {"max_clicks": 20})
        results["limit_seconds"] = await scenario(desk, backend, "limit_seconds", True, {"max_seconds": 3})
    except _AreaOnly:
        pass
    finally:
        await desk.done()
    checks = ({} if only_area else judged_questions(judge(results), results)) | judge_area(area)
    for result in results.values():
        result.pop("spans", None)
    return {"measured": {"scenarios": results, "area": area, "bench_seconds": seconds, "area_seconds": area_seconds},
            "checks": checks}


class _AreaOnly(Exception):
    """--area-only: the control mode's scenarios are skipped."""


class RealDesk:
    """The real driver and two throwaway Chrome windows per scenario."""

    def __init__(self, connection):
        from openskydive_bridge.foreground import MacForeground
        from openskydive_bridge.hands_off import desktop_idle

        self.connection = connection
        self.foreground = MacForeground()
        self.idle = desktop_idle()
        self.windows, self.server = [], None

    def front(self):
        return self.foreground.front()

    async def open(self, name, change_after=0, move_after=0):
        title = f"OSD counter {name} {secrets.token_hex(3)}"
        await common.none_titled(self.connection.call, title)
        self.server = common.PageServer()
        url = f"{self.server.url}counter.html?change_after={change_after}&move_after={move_after}&label=osd-{name}"
        self.windows = [common.ChromeWindow(url, title, **LEFT)]
        time.sleep(3)
        app = await common.our_window(self.connection.call, title)
        self.windows.append(common.ChromeWindow(self.server.url + "animate.html", "osd yours", **RIGHT))
        time.sleep(3)  # the small one is in front now: it stands for your app
        return app, self.connection.call

    async def open_grid(self, name, variant):
        title = f"OSD grid {name} {secrets.token_hex(3)}"
        await common.none_titled(self.connection.call, title)
        self.server = common.PageServer()
        url = f"{self.server.url}grid.html?variant={variant}&after={AREA_AFTER}"
        self.windows = [common.ChromeWindow(url, title, **LEFT)]
        time.sleep(3)
        app = await common.our_window(self.connection.call, title)
        self.windows.append(common.ChromeWindow(self.server.url + "animate.html", "osd yours", **RIGHT))
        time.sleep(3)  # the small one is in front now: it stands for your app
        return app, self.connection.call

    async def move(self, step):
        """Your input, as the desktop sees it: an arrow key through the driver's Computer.press_key."""
        key = "Down" if step % 2 == 0 else "Up"
        result = await self.connection.call("computer_use", {"title": "Press an arrow key",
                                                             "code": f"computer.press_key({key!r})"})
        if getattr(result, "isError", False):
            raise RuntimeError(f"the driver did not press {key}: {str(result.content)[:200]}")

    def page_result(self):
        time.sleep(0.3)  # the page posts after each click
        return self.server.results[-1] if self.server and self.server.results else None

    async def close(self):
        for window in self.windows:
            window.close()
        self.windows = []
        if self.server:
            self.server.close()

    async def done(self):
        await self.connection.close()


class DryDesk:
    """Stand-ins for the driver, the counter page, the desktop's idle time and the front app, in this process.

    Its pictures are delivered as the driver delivers them (the window's 480x360 px and the rulers), its text
    recognition answers in the pixels of a 2x capture, and it runs the bridge's own read code to answer.
    """

    SIZE, SCALE = (480, 360), 2

    def __init__(self):
        self.last_input = 0.0
        self.front_pid = 1
        self.foreground = SimpleNamespace(front=lambda: self.front_pid, bring_back=self._bring_back, name=lambda pid: None)
        self.idle = lambda: time.monotonic() - self.last_input

    def _bring_back(self, pid):
        self.front_pid = pid
        return True

    def front(self):
        return self.front_pid

    async def open(self, name, change_after=0, move_after=0):
        self.count = self.misses = 0
        self.first = self.last = None
        self.change_after, self.move_after = change_after, move_after
        self.label, self.left = "Add one", 120
        self.front_pid = 2
        return "Google Chrome", self.call

    async def call(self, name, arguments):
        import re

        code = arguments["code"]
        if ".read(" in code:
            await asyncio.sleep(0.25)  # about what a real read takes, so a cycle is as long as on the desktop
            return self._look(code)
        await asyncio.sleep(0.05)
        found = re.search(r"point\(\((\d+), (\d+)\)\)", code)
        if found:
            self.front_pid = 3  # the clicked window comes to the front
            self.last_input = time.monotonic()
            x, y = int(found[1]), int(found[2])
            if self.left <= x < self.left + 160 and 200 <= y < 260:
                self.count += 1
                now = time.monotonic() * 1000
                self.first, self.last = self.first or now, now
                if self.count == self.change_after:
                    self.label = "Reset"
                if self.count == self.move_after:
                    self.left = 280
            else:
                self.misses += 1
        return SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=GLOBAL)])

    def _look(self, code):
        from PIL import Image, ImageDraw, ImageFont

        from openskydive_bridge.window_frames import RULERS

        width, height = self.SIZE
        image = Image.new("RGB", (width + RULERS[0], height + RULERS[1]), (232, 232, 232))
        image.paste((244, 244, 244), (0, 0, width, height))
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=22)
        lines = []

        def text(label, x, y, fill=(17, 17, 17)):
            draw.text((x, y), label, fill=fill, font=font, anchor="lm")
            left, top, right, bottom = draw.textbbox((x, y), label, font=font, anchor="lm")
            lines.append(SimpleNamespace(label=label, rect=tuple(v * self.SCALE for v in
                                                                 (left, top, right - left, bottom - top))))

        text("Counter", 40, 40)
        text(f"Count {self.count}", 40, 100)
        draw.rounded_rectangle((self.left, 200, self.left + 160, 260), 10, fill=(47, 107, 255))
        text(self.label, self.left + 30, 230, (255, 255, 255))
        return driver_reply(image, (width * self.SCALE, height * self.SCALE), lines, code)

    async def move(self, step):
        self.last_input = time.monotonic()

    def page_result(self):
        return {"count": self.count, "misses": self.misses, "first_ms": self.first, "last_ms": self.last,
                "label": self.label, "left": self.left}

    async def close(self):
        return

    async def done(self):
        return


def driver_reply(image, source: tuple[int, int], lines, code: str, window: str | None = None):
    """What the driver answers to the bridge's read code for this picture: caption, printed text lines, picture."""
    import contextlib
    import io
    import struct
    from io import BytesIO

    out = BytesIO()
    image.save(out, "PNG")
    header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", *source)
    observation = SimpleNamespace(screenshot=header, visual=SimpleNamespace(elements=tuple(lines), detail=""))
    computer = SimpleNamespace(app=lambda selector: SimpleNamespace(read=lambda **options: observation))
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        exec(code, {"computer": computer})  # noqa: S102 - the bridge's own read code, as the driver runs it
    caption = (f"Image 1.1\nImage: window {image.width}x{image.height} px\n"
               + (f'Window 0: "{window}", App: Google Chrome\n' if window else "")
               + "Window state (independent samples during capture): onScreen=true; ownerForeground=true.\n")
    return SimpleNamespace(isError=False, content=[
        SimpleNamespace(type="text", text=caption + printed.getvalue()),
        SimpleNamespace(type="image", data=base64.b64encode(out.getvalue()).decode())])


class DryAreaModel:
    """Stand-in for the model on the board in --dry-run: the blocks of the lit colour, top to bottom; on its first call
    and every other one it points at the topmost (the lit cell, on the grid above the look-alikes' strip), on the
    others at a look-alike below it in turn, as a model taken in by one would. None: a guess with a low score."""

    name = "dry-area"

    def __init__(self):
        self.calls = 0

    def locate(self, image, description):
        from openskydive_bridge.locate_model import Located

        blobs = lit_blobs(image)
        call, self.calls = self.calls, self.calls + 1
        if not blobs:
            return Located(1, 1, 0.05)
        box = blobs[0] if call % 2 == 0 or len(blobs) == 1 else blobs[1 + (call // 2) % (len(blobs) - 1)]
        return Located((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 0.9)


def lit_blobs(image, step: int = 3) -> list[tuple[int, int, int, int]]:
    """Boxes of the touching patches of the lit colour, sampled every ``step`` px, sorted top to bottom."""
    rgb = image.convert("RGB")
    pixels = rgb.load()
    found = {(x, y) for y in range(0, rgb.height, step) for x in range(0, rgb.width, step)
             if all(abs(a - b) <= 40 for a, b in zip(pixels[x, y], LIT))}
    boxes = []
    while found:
        todo = [found.pop()]
        xs, ys = [], []
        while todo:
            x, y = todo.pop()
            xs.append(x)
            ys.append(y)
            for near in ((x + step, y), (x - step, y), (x, y + step), (x, y - step)):
                if near in found:
                    found.discard(near)
                    todo.append(near)
        boxes.append((min(xs), min(ys), max(xs) + 1, max(ys) + 1))
    return sorted(boxes, key=lambda box: (box[1], box[0]))


class DryGrid(DryDesk):
    """Stand-in for pages/grid.html in its Chrome window: the same layout (1 picture px per CSS px), the same rules
    for what a click counts as, and the driver's delivery of its pictures (rulers, a 2x capture's text lines, the
    window's caption)."""

    SIZE, SCALE = (640, 600), 2

    async def open_grid(self, name, variant):
        import random

        self.variant, self.rng = variant, random.Random(7)
        self.lit, self.relit, self.grey_until = self.rng.randrange(GRID_N * GRID_N), False, 0.0
        self.hits = self.wrong = self.misses = self.after_event = self.twice_hits = 0
        self.event_at = self.first = self.last = None
        self.title = f"OSD grid {name}"
        self.front_pid = 2
        return "Google Chrome", self.call

    def _cell(self, index):
        left, top = GRID_PANEL[0] + GRID_PAD, GRID_PANEL[1] + GRID_PAD
        x, y = left + (index % GRID_N) * (GRID_SIDE + GRID_GAP), top + (index // GRID_N) * (GRID_SIDE + GRID_GAP)
        return x, y, x + GRID_SIDE, y + GRID_SIDE

    def _lookalikes(self):
        return [(GRID_PANEL[0] + left, GRID_PANEL[1] + top, GRID_PANEL[0] + left + width, GRID_PANEL[1] + top + height,
                 words) for left, top, width, height, words in GRID_LOOKALIKES.get(self.variant, [])]

    def _shown_lit(self):
        return None if self.lit is None or time.monotonic() < self.grey_until else self.lit

    async def call(self, name, arguments):
        import re

        code = arguments["code"]
        if ".read(" in code:
            await asyncio.sleep(0.25)
            return self._look(code)
        await asyncio.sleep(0.05)
        found = re.search(r"point\(\((\d+), (\d+)\)\)", code)
        if found:
            self.front_pid = 3
            self.last_input = time.monotonic()
            self._click(int(found[1]), int(found[2]))
        return SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=GLOBAL)])

    def _click(self, x, y):
        def inside(box):
            return box[0] <= x < box[2] and box[1] <= y < box[3]

        now = time.monotonic() * 1000
        self.first, self.last = self.first or now, now
        if self.event_at is not None:
            self.after_event += 1
        over = self.event_at is not None and inside(_box(GRID_PANEL if self.variant == "overlay" else GRID_DIALOG))
        lit = self._shown_lit()
        if over or any(inside(item[:4]) for item in self._lookalikes()):
            self.wrong += 1
        elif lit is not None and inside(self._cell(lit)):
            self.hits += 1
            if self.variant == "twice" and not self.relit:
                self.relit, self.grey_until = True, time.monotonic() + 0.25
            else:
                self.twice_hits += self.relit
                self.relit = False
                self.lit = self.rng.choice([i for i in range(GRID_N * GRID_N) if i != lit])
            if self.variant in ("overlay", "dialog") and self.hits == AREA_AFTER and self.event_at is None:
                self.event_at = self.hits
        else:
            self.misses += 1

    def _look(self, code):
        from PIL import Image, ImageDraw, ImageFont

        from openskydive_bridge.window_frames import RULERS

        width, height = self.SIZE
        image = Image.new("RGB", (width + RULERS[0], height + RULERS[1]), (232, 232, 232))
        image.paste((244, 244, 244), (0, 0, width, height))
        draw = ImageDraw.Draw(image)
        lines = []

        def text(label, x, y, fill=(17, 17, 17), size=22):
            font = ImageFont.load_default(size=size)
            draw.text((x, y), label, fill=fill, font=font, anchor="mm")
            left, top, right, bottom = draw.textbbox((x, y), label, font=font, anchor="mm")
            lines.append(SimpleNamespace(label=label, rect=tuple(v * self.SCALE for v in
                                                                 (left, top, right - left, bottom - top))))

        text("Lit cells", 110, 34)
        text(f"Score {self.hits}", 100, 82)
        draw.rectangle(_corners(_box(GRID_PANEL)), fill=PANEL)
        lit = self._shown_lit()
        for index in range(GRID_N * GRID_N):
            draw.rectangle(_corners(self._cell(index)), fill=LIT if index == lit else GREY_CELL)
        for x0, y0, x1, y1, words in self._lookalikes():
            draw.rectangle(_corners((x0, y0, x1, y1)), fill=LIT)
            if words:
                text(words, (x0 + x1) // 2, (y0 + y1) // 2, (255, 255, 255), 18)
        if self.event_at is not None and self.variant == "overlay":
            box = _box(GRID_PANEL)
            part = image.crop(box)
            image.paste(Image.blend(part, Image.new("RGB", part.size, (0, 0, 0)), 0.45), box[:2])
        if self.event_at is not None and self.variant == "dialog":
            x0, y0, x1, y1 = _box(GRID_DIALOG)
            draw.rectangle(_corners((x0, y0, x1, y1)), fill=(58, 58, 70))
            text("Out of lives", (x0 + x1) // 2, y0 + 52, (255, 255, 255))
            text("Continue for 10 coins?", (x0 + x1) // 2, y0 + 92, (255, 255, 255), 18)
            draw.rectangle(_corners(((x0 + x1) // 2 - 50, y0 + 140, (x0 + x1) // 2 + 50, y0 + 180)), fill=(240, 240, 240))
            text("OK", (x0 + x1) // 2, y0 + 160, (17, 17, 17), 20)
        return driver_reply(image, (width * self.SCALE, height * self.SCALE), lines, code, window=self.title)

    def page_result(self):
        return {"variant": self.variant, "hits": self.hits, "wrong": self.wrong, "misses": self.misses,
                "after_event": self.after_event, "twice_hits": self.twice_hits, "event_at": self.event_at,
                "first_ms": self.first, "last_ms": self.last}


def _box(rect):
    left, top, width, height = rect
    return left, top, left + width, top + height


def _corners(box):
    """PIL's rectangle takes its last pixel; a box's right and bottom are excluded."""
    return box[0], box[1], box[2] - 1, box[3] - 1


def extra(parser):
    parser.add_argument("--seconds", type=int, default=None,
                        help=f"how long the bench scenario clicks (default {PAGE_SECONDS}; dry run 3)")
    parser.add_argument("--area-seconds", type=int, default=None,
                        help=f"how long each area scenario may click (default {AREA_SECONDS}; dry run 4)")
    parser.add_argument("--area-only", action="store_true", help="run only the area mode's scenarios")


if __name__ == "__main__":
    arguments = common.arguments(__doc__.splitlines()[0], extra)
    common.write_result("click_bench", arguments, asyncio.run(run(arguments)))
