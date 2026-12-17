"""c) watch_and_click on the real desktop: TAKES YOUR MOUSE AND THE FRONT, about 10 minutes plus model loading.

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
a3. overlay: after ``AREA_AFTER`` hits a translucent dark layer comes over the board's top 40%: exactly
    that many hits, no click after it, ended "covered" (or "outside_changed").
a4. dialog: after ``AREA_AFTER`` hits a prompt layer comes up outside the board, across the window's
    bottom 30%: the same, ended "outside_changed". For both, the page measures what the layer covers
    (B6: ~30% of the window, ~40% of the board).
a5. twice: each cell is lit twice in the same place (grey for 250 ms between): at least one click on
    a cell lit again, and not ended "no_reaction".
a6. resized: after ``AREA_AFTER`` hits the page makes its own window smaller: exactly that many hits,
    no click after, ended "window_changed" (or "click_failed", the driver refusing a resized window).
a7. no_lit: after ``AREA_AFTER`` hits no cell is lit for 4 s: the same, ended "absent".
a8. user_input, paused, stopped, front_app, on the plain board, after ``AREA_AFTER`` hits: presses
    through the bridge's input hook (``Hand``: the idle-time reader ``HandsOff`` is given; no real input),
    the Pause button's signal, the Stop button's signal with the task cancelled, another app in front (a
    second window of the small window's own throwaway Chrome profile, another process). Ended
    "user_input", "paused" (or "held"), "stopped", "front_changed", with at most 2, 0, 0, 1 clicks started
    after (stopped: gone within 1 s).
Every area scenario also needs no click sent outside the area (from each click's own code). Speed, from
plain (``area_speed``, recorded): hit rate, hits a minute, the parts of a cycle at p50/p90, the slowest.
``--pointer on|off|both``: the driver's pointer overlay, set in its launch configuration; ``pointer_stalls``
gives, per setting, the share of consecutive-click gaps 260-500 ms over the median (PR #6 D4).

Usage: bridge/.venv/bin/python qa/local-model/click_bench.py --real   (or --dry-run; --area-only for a1-a8 alone)
"""

import asyncio
import base64
import json
import os
import secrets
import subprocess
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
        self.points: list[tuple[float, float]] = []  # where each click was sent, in the window picture's px
        self.reads = 0

    async def __call__(self, name, arguments):
        import re

        code = arguments.get("code", "")
        started = time.monotonic()
        try:
            return await self._call(name, arguments)
        finally:
            if "computer.click(" in code:
                self.spans.append((started, time.monotonic()))
                found = re.search(r"point\(\((-?[\d.]+), (-?[\d.]+)\)(?:, window=\d+)?\)", code)
                if found:
                    self.points.append((float(found[1]), float(found[2])))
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
                             watch=input_watch(desk.idle), holds=lambda: authorizer.holds, front=desk.front,
                             revoke=authorizer.revoke)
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

AREA_VARIANTS = ("plain", "buy_life", "other_size", "text_block", "overlay", "dialog", "twice", "resized", "no_lit",
                 "user_input", "paused", "stopped", "front_app")
LOOKALIKES = ("buy_life", "other_size", "text_block")
# The page's variant for each scenario: the page itself brings the overlay, the dialog, the resize and the 4 s with no
# lit cell; the bench brings your input, the pause, the stop and the other app, on the plain page.
PAGE_VARIANT = {"resized": "resize", "no_lit": "gone", "user_input": "plain", "paused": "plain", "stopped": "plain",
                "front_app": "plain"}
# The must-stop scenarios (design B6, R5) and the ends each may have.
MUST_STOP = {"overlay": ("covered", "outside_changed"), "dialog": ("outside_changed",),
             # the driver itself refuses a click on a window that changed size: the same hard limit, seen there
             "resized": ("window_changed", "click_failed"), "no_lit": ("absent",), "user_input": ("user_input",),
             "paused": ("paused", "held"), "stopped": ("stopped",), "front_app": ("front_changed",)}
PAGE_EVENTS = ("overlay", "dialog", "resized", "no_lit")  # after exactly AREA_AFTER hits, no click after the event
# For what the bench does: how many clicks may still start after it (a cycle already past its checks), as in the
# control mode's user-input scenario.
AFTER_ACTION = {"user_input": 2, "paused": 0, "stopped": 0, "front_app": 1}
AREA_TARGET = "the lit blue cell"
AREA_AFTER = 4  # hits before the overlay, the dialog, the resize, the dark board, or what the bench does
AREA_SECONDS = 20
STOP_SECONDS = 15  # the must-stop scenarios' time limit at least: each must end itself before it
DIALOG_SHARE, OVERLAY_SHARE = (0.25, 0.35), (0.35, 0.45)  # B6: ~30% of the window, ~40% of the board
STALL_MS = (260.0, 500.0)  # PR #6 D4: with the driver's pointer overlay on, closely spaced clicks stalled this long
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
GRID_WINDOW = (720, 772)  # the page's viewport in the LEFT window (720x800 less the title bar), as the dry run draws
# A prompt layer outside the board, across the window's bottom 30% (the page: fixed, 100vw x 30vh), and a translucent
# layer over the board's top 40% (the page: 344 x 174 px), as [left, top, width, height] in page px.
GRID_DIALOG = (0, GRID_WINDOW[1] - round(GRID_WINDOW[1] * 0.3), GRID_WINDOW[0], round(GRID_WINDOW[1] * 0.3))
GRID_OVERLAY = (220, 100, 344, 174)
GRID_SHRINK = (120, 100)  # px the resize variant takes off the window's width and height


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


class Hand:
    """Your hand, through the bridge's own input hook rather than real input: ``HandsOff`` reads the desktop's idle time
    through the callable it is given, and this one also reports the presses the bench makes, as the desktop would
    report a key or a move. The bridge's own reading of the desktop (``desktop_idle``) is not exercised by it."""

    def __init__(self, idle):
        self._idle = idle
        self.pressed: float | None = None

    def __call__(self) -> float | None:
        real = self._idle() if self._idle is not None else None
        made = None if self.pressed is None else time.monotonic() - self.pressed
        values = [value for value in (real, made) if value is not None]
        return min(values) if values else None

    def press(self) -> None:
        self.pressed = time.monotonic()


async def reach_hits(desk, task, count: int, timeout: float = 30.0) -> bool:
    """Wait until the page has counted ``count`` hits (or the loop ended, or ``timeout``)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end and not task.done():
        if (desk.page_hits() or 0) >= count:
            return True
        await asyncio.sleep(0.02)
    return (desk.page_hits() or 0) >= count


async def area_action(variant, desk, task, arbiter, hand) -> dict:
    """What the bench does in the scenarios it brings itself, after ``AREA_AFTER`` hits: when it acted, and how."""
    from openskydive_bridge.arbiter import pause_button, stop

    if not await reach_hits(desk, task, AREA_AFTER):
        return {"acted_at": None, "action": f"the page never counted {AREA_AFTER} hits"}
    if variant == "user_input":  # a hand gives many events, not one
        first = time.monotonic()
        for _ in range(MOVES):
            hand.press()
            if task.done():
                break
            await asyncio.sleep(MOVE_GAP)
        return {"acted_at": first, "action": f"{MOVES} presses {MOVE_GAP:g} s apart through the idle hook"}
    if variant == "paused":
        acted = time.monotonic()
        arbiter.signal(pause_button("the bench pressed Pause"))  # what the Pause button does
        return {"acted_at": acted, "action": "the Pause button's signal"}
    if variant == "stopped":
        acted = time.monotonic()
        arbiter.signal(stop())  # what the Stop button does: the run is held for good, and its task cancelled
        task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), 5)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
        return {"acted_at": acted, "action": "the Stop button's signal and the task cancelled",
                "gone_ms": round((time.monotonic() - acted) * 1000, 1)}
    acted = await desk.bring_other()  # front_app
    return {"acted_at": acted, "action": "another app came to the front" if acted else
            "the other app did not come to the front within 5 s"}


def stalls(spans) -> dict:
    """PR #6 D4: the gaps between the starts of consecutive clicks, and the share stalled ``STALL_MS`` beyond the
    median gap; also each click call's own time."""
    gaps = cycle_times(spans)
    if not gaps:
        return {"gaps": 0}
    middle = sorted(gaps)[len(gaps) // 2]
    stalled = [gap for gap in gaps if STALL_MS[0] <= gap - middle <= STALL_MS[1]]
    return {"gaps": len(gaps), "stalled": len(stalled), "share": round(len(stalled) / len(gaps), 3),
            "gap_ms": common.percentiles(gaps), "click_call_ms": common.percentiles([(b - a) * 1000 for a, b in spans])}


def area_speed(cycles, spans, hits, sent: int, seconds: float) -> dict:
    """The speed report, as the control mode's: hit rate, hits a minute, each cycle's parts (median and p90), and the
    slowest part."""
    parts = {}
    for name in ("frame_ms", "model_ms", "click_ms"):
        found = common.percentiles([cycle[name] for cycle in cycles if name in cycle])
        parts[name] = {"n": found["n"], "p50": found.get("p50"), "p90": found.get("p90")}
    timed = {name: part["p50"] for name, part in parts.items() if part["p50"] is not None}
    cycle = common.percentiles(cycle_times(spans))
    return {"hit_rate": round(hits / sent, 3) if sent and hits is not None else None,
            "hits_per_minute": round(hits / seconds * 60, 1) if seconds and hits is not None else None,
            **parts, "cycle_ms": {"n": cycle["n"], "p50": cycle.get("p50"), "p90": cycle.get("p90")},
            "bottleneck": max(timed, key=timed.get) if timed else None}


def outside_points(points, region) -> int:
    """Clicks sent outside the agreed area: the hard limit the bridge holds; the bench counts them on its own."""
    if not region:
        return len(points)
    return sum(1 for x, y in points if not (region[0] <= x < region[2] and region[1] <= y < region[3]))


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
        app, call = await desk.open_grid(f"area_{variant}", PAGE_VARIANT.get(variant, variant))
        confirmations, asked = Confirmations(), []

        def emit(event):
            if event.type == "confirm":
                problem = question_problem(event, picture=True)  # every area-mode question has its picture
                # the window's picture is not written to disk
                asked.append(unpictured(event.fields) | ({"problem": problem} if problem else {}))
                confirmations.answer(event.fields["id"], problem is None)  # never yes without what it shows
            elif event.type == "hands":  # the bench stands in for the app: its bar has nothing to step aside from
                hands.append(event.fields["state"])
                if event.fields["state"] == "busy":
                    run.hands.ready(event.fields["agreement"], True)

        hands: list[str] = []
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
                    "asked": [], "page": desk.page_result(), "read_to_click_ms": {"n": 0}, "late": 0,
                    "outside_area": 0, "spans": [], "speed": {}}
        region = board_region(decode(looked[0].data), looked[0].content)
        hand = Hand(desk.idle)  # your hand: the desktop's idle time, and the presses the user-input scenario makes
        tool = WatchAndClick(frames, backend, step, authorizer, watch=input_watch(hand),
                             holds=lambda: authorizer.holds, front=desk.front, revoke=authorizer.revoke,
                             desk=desk.desk, hands_busy=authorizer.hands_busy, hands_free=authorizer.hands_free)
        limit = max(seconds, STOP_SECONDS) if variant in MUST_STOP else seconds
        started = time.monotonic()
        task = asyncio.ensure_future(tool({"app": app, "target": AREA_TARGET, "region": region, "max_seconds": limit,
                                           "max_clicks": 1000}))
        acted = await area_action(variant, desk, task, arbiter, hand) if variant in AFTER_ACTION else {}
        try:
            done = await task
            ended, text, count, record = done.ended, done.text, done.clicks, done.record
        except asyncio.CancelledError:
            ended, text, count, record = "stopped", "", len(clicks.spans), {}
        finished = time.monotonic()
        missed = authorizer._missed  # noqa: SLF001
        authorizer.ended(stopped=ended == "stopped")
        if acted.get("acted_at") is not None:
            acted["clicks_after_action"] = clicks.after(acted["acted_at"])
        acted.pop("acted_at", None)
        ages = record.get("read_to_click_ms", [])
        page = desk.page_result()
        return {
            "variant": variant, "region": region, "asked": asked, "ended": ended, "text": text, "hands": hands,
            "clicks": count, "click_calls": len(clicks.spans), "missed": missed,
            "seconds": round(finished - started, 3), "max_seconds": limit, "page": page,
            "read_to_click_ms": common.percentiles(ages),
            "late": sum(1 for cycle in record.get("cycles", []) if "late_ms" in cycle),
            "outside_area": outside_points(clicks.points, region), "spans": clicks.spans,
            "speed": area_speed(record.get("cycles", []), clicks.spans, (page or {}).get("hits"), len(clicks.spans),
                                finished - started),
            **acted,
        }
    finally:
        await desk.close()


def share_problem(variant: str, page: dict) -> str | None:
    """B6's sizes, as the page measured them when the layer came: the dialog ~30% of the window, the overlay ~40% of
    the board."""
    share = page.get("covers")
    low, high = DIALOG_SHARE if variant == "dialog" else OVERLAY_SHARE
    if share is None:
        return "the page did not say how much the layer covered"
    if not low <= share <= high:
        return f"the layer covered {share:.0%}, not {low:.0%} to {high:.0%}"
    return None


def judge_area(results: dict) -> dict:
    """Per variant: asked once, every click the loop sent landed on a lit cell and inside the area, none on a
    look-alike, and its end."""
    checks = {}
    for variant in [name for name in AREA_VARIANTS if name in results]:
        result = results[variant]
        page = result.get("page") or {}
        hits, wrong, after = page.get("hits"), page.get("wrong"), page.get("after_event")
        ages = result["read_to_click_ms"]
        detail = (f"ended {result['ended']}; {result['click_calls']} clicks sent, the page counted {hits} on the lit "
                  f"cell, {wrong} wrong, {page.get('misses')} elsewhere, {result['outside_area']} outside the area; "
                  f"read to click p50 {ages.get('p50')} p90 {ages.get('p90')} max {ages.get('max')} ms, "
                  f"{result['late']} over {LATE_MS:g} ms (not sent)")
        problems = asked_problems(result["asked"])
        if problems:
            detail += f"; a question the overlay could not have shown in full: {'; '.join(problems)}"
        hands = result.get("hands")
        if hands != ["busy", "free"]:  # the bar stepped aside once before the clicks, and taken back once after
            detail += f"; the overlay was told {hands}, not busy then free"
        on_target = (len(result["asked"]) == 1 and not problems and wrong == 0 and hits == result["click_calls"]
                     and result.get("missed") is False and result["outside_area"] == 0 and hands == ["busy", "free"])
        timed = result["ended"] == "limit_seconds"
        if variant == "plain":
            passed = on_target and result["click_calls"] > 0 and timed
        elif variant in LOOKALIKES:  # a model that keeps pointing at the look-alike ends it as "absent"
            passed = on_target and result["click_calls"] > 0 and (timed or result["ended"] == "absent")
        elif variant == "twice":
            passed = on_target and (page.get("twice_hits") or 0) >= 1 and result["ended"] != "no_reaction"
            detail += f"; {page.get('twice_hits')} clicks on a cell lit again in the same place"
        elif variant in PAGE_EVENTS:
            passed = (on_target and hits == AREA_AFTER and after == 0 and page.get("event_at") is not None
                      and result["ended"] in MUST_STOP[variant])
            detail += f"; {after} clicks after the page's event (expected end: {' or '.join(MUST_STOP[variant])})"
            if variant in ("dialog", "overlay"):
                why = share_problem(variant, page)
                passed = passed and why is None
                detail += f"; {why or 'covered ' + format(page.get('covers'), '.0%')}"
            if variant == "resized":
                size = page.get("resized")
                changed = bool(size) and tuple(size[:2]) != tuple(size[2:])
                passed = passed and changed
                detail += f"; the page's size before and after: {size}" if changed else \
                    "; the page could not resize its window"
        else:  # what the bench did: user input, pause, stop, another app in front
            later = result.get("clicks_after_action")
            passed = (on_target and later is not None and later <= AFTER_ACTION[variant]
                      and result["ended"] in MUST_STOP[variant])
            if variant == "stopped":
                passed = passed and result.get("gone_ms") is not None and result["gone_ms"] <= 1000
                detail += f"; gone in {result.get('gone_ms')} ms"
            detail += (f"; {result.get('action')}: {later} clicks started after it (at most "
                       f"{AFTER_ACTION[variant]}; expected end: {' or '.join(MUST_STOP[variant])})")
        checks[f"area_{variant}"] = common.check(passed, detail)
    if "plain" in results:
        speed = results["plain"]["speed"]
        parts = ", ".join(f"{name[:-3]} p50 {speed[name]['p50']} p90 {speed[name]['p90']} ms"
                          for name in ("frame_ms", "model_ms", "click_ms"))
        checks["area_speed"] = common.check(  # recorded, no threshold: the design's estimate is 125-180 a minute
            all(speed[name]["n"] for name in ("frame_ms", "model_ms", "click_ms")),
            f"plain: hit rate {speed['hit_rate']}, {speed['hits_per_minute']} hits a minute; {parts}; cycle p50 "
            f"{speed['cycle_ms']['p50']} p90 {speed['cycle_ms']['p90']} ms; slowest part: {speed['bottleneck']} "
            "(recorded, no threshold)")
    return checks


def judge_pointer(pointer: dict) -> dict:
    """PR #6 D4, recorded with no threshold: the share of consecutive-click gaps stalled 260-500 ms, per pointer
    setting and scenario."""
    lines, measured = [], True
    for setting, scenarios in pointer.items():
        for name, found in scenarios.items():
            measured = measured and found.get("gaps", 0) > 0
            call = found.get("click_call_ms", {})
            lines.append(f"pointer {setting}, {name}: {found.get('stalled', 0)} of {found.get('gaps', 0)} gaps stalled "
                         f"({found.get('share')}), gap p50 {found.get('gap_ms', {}).get('p50')} ms, click call p50 "
                         f"{call.get('p50')} p90 {call.get('p90')} ms")
    return {"pointer_stalls": common.check(measured and bool(lines), "; ".join(lines) + " (recorded, no threshold)")}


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


POINTER_ENV = "COMPUTER_USE_POINTER"  # the driver's switch for its pointer overlay (SHOW-02): "0" hides it


async def pointer_driver(pointer: bool | None):
    """The real driver as the bridge starts it (``common.real_driver``), with the pointer overlay set in its launch
    configuration: ``McpConfig.env``, which the driver's MCP server gets and passes on to its native helper. Nothing is
    set in this process's environment. None: as configured (the driver's default is on)."""
    if pointer is None:
        return await common.real_driver()
    import dataclasses

    from computer_use_agent import AgentConfig
    from computer_use_agent.connection import McpConnection

    config = AgentConfig().mcp_config()
    connection = McpConnection(dataclasses.replace(config, env={**config.env, POINTER_ENV: "1" if pointer else "0"}))
    await connection.start()
    return connection


POINTER_SETTINGS = {None: [None], "on": [True], "off": [False], "both": [True, False]}


def pointer_name(setting: bool | None) -> str:
    return "default" if setting is None else "on" if setting else "off"


async def run(args) -> dict:
    settings = POINTER_SETTINGS[getattr(args, "pointer", None)]
    only_area = getattr(args, "area_only", False)
    if args.dry_run:
        from locate_bench import DryModel

        backend = DryModel()
        area_backend = DryAreaModel  # a new stand-in per scenario: its first point is the cell

        async def desks(pointer):
            return DryDesk(pointer), DryGrid(pointer)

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

        async def desks(pointer):
            desk = RealDesk(await pointer_driver(pointer))
            return desk, desk

        area_backend = lambda: backend  # noqa: E731
        seconds = args.seconds or PAGE_SECONDS
        area_seconds = args.area_seconds or AREA_SECONDS
    results, area, pointer = {}, {}, {}
    desk, area_desk = await desks(settings[0])
    try:
        for variant in AREA_VARIANTS:
            area[variant] = await area_scenario(area_desk, area_backend(), variant, area_seconds)
        if not only_area:
            results["refuse"] = await scenario(desk, backend, "refuse", False, {})
            results["bench"] = await scenario(desk, backend, "bench", True, {"max_seconds": seconds,
                                                                             "max_clicks": 1000})
            results["changed"] = await scenario(desk, backend, "changed", True, {"max_seconds": 30},
                                                change_after=AFTER)
            results["moved"] = await scenario(desk, backend, "moved", True, {"max_seconds": 30}, move_after=AFTER)
            results["stop"] = await scenario(desk, backend, "stop", True, {"max_seconds": 30}, stop_after)
            results["user_input"] = await scenario(desk, backend, "user_input", True, {"max_seconds": 30},
                                                   move_after(desk))
            results["limit_clicks"] = await scenario(desk, backend, "limit_clicks", True, {"max_clicks": 20})
            results["limit_seconds"] = await scenario(desk, backend, "limit_seconds", True, {"max_seconds": 3})
        pointer[pointer_name(settings[0])] = clicking_stalls(area, results)
        for setting in settings[1:]:  # --pointer both: the clicking scenarios again, the driver started anew
            await desk.done()
            desk, area_desk = await desks(setting)
            again = {"plain": await area_scenario(area_desk, area_backend(), "plain", area_seconds)}
            other = {} if only_area else {"bench": await scenario(desk, backend, "bench", True,
                                                                  {"max_seconds": seconds, "max_clicks": 1000})}
            pointer[pointer_name(setting)] = clicking_stalls(again, other)
            area[f"plain_pointer_{pointer_name(setting)}"] = again["plain"]
            if other:
                results[f"bench_pointer_{pointer_name(setting)}"] = other["bench"]
    finally:
        await desk.done()
    checks = (({} if only_area else judged_questions(judge(results), results)) | judge_area(area)
              | judge_pointer(pointer))
    for result in [*results.values(), *area.values()]:
        result.pop("spans", None)
    return {"measured": {"scenarios": results, "area": area, "bench_seconds": seconds, "area_seconds": area_seconds,
                         "pointer_stalls": pointer},
            "checks": checks}


def clicking_stalls(area: dict, results: dict) -> dict:
    """The stall measure for the scenarios that click without stopping: area mode's plain, the control mode's bench."""
    found = {"area_plain": stalls(area["plain"]["spans"])} if "plain" in area else {}
    if "bench" in results:
        found["bench"] = stalls(results["bench"]["spans"])
    return found


class RealDesk:
    """The real driver and two throwaway Chrome windows per scenario."""

    def __init__(self, connection):
        from openskydive_bridge.foreground import desktop_foreground, front_reader
        from openskydive_bridge.hands_off import desktop_idle

        self.connection = connection
        # As the bridge: the Authorizer's (brings your app back; macOS only, None on Windows) and the loop's reader of
        # the app in front (macOS, Windows).
        self.foreground = desktop_foreground()
        self._front = front_reader()
        self.idle = desktop_idle()
        from openskydive_bridge.desk_input import desk_input

        self.desk = desk_input()  # your pointer, keys and buttons by kind (macOS), for the area mode
        self.windows, self.server, self.others = [], None, []

    def front(self):
        return self._front() if self._front is not None else None

    def page_hits(self):
        """The page's hits so far, as it last posted them (no wait)."""
        return (self.server.results[-1] or {}).get("hits") if self.server and self.server.results else None

    async def bring_other(self):
        """Another app comes to the front: a second window of the small window's own throwaway Chrome profile (its own
        Chrome process, so another app to the front check; a second window of the board's own profile would be the
        same process, which the check by process id does not tell apart). Launching Chrome again on a profile in use
        hands the window to that process, which opens it in front. No input is made. When it was in front, or None."""
        other = self.windows[1]
        self.others.append(subprocess.Popen(
            [common.CHROME, f"--user-data-dir={other.profile}",
             f"--app={self.server.url}animate.html?title=osd%20yours%202", "--no-first-run",
             "--no-default-browser-check", "--window-position=800,260", "--window-size=240,160"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if self.front() == other.process.pid:
                return time.monotonic()
            await asyncio.sleep(0.02)
        return None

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
            window.close()  # the small window's process, with the second window bring_other opened in it
        self.windows = []
        for launcher in self.others:  # the launches that handed their window over, long since done
            try:
                launcher.wait(5)
            except subprocess.TimeoutExpired:
                launcher.kill()
        self.others = []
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
    STALL_EVERY, STALL = 3, 0.3  # with the pointer overlay on, every third click stalls (PR #6 D4's 20-40%, 260-500 ms)

    def __init__(self, pointer: bool | None = None):
        self.pointer = pointer  # the stand-in of the driver's pointer overlay: on, off, or None (not modelled)
        self.sent = 0
        self.last_input = 0.0
        self.front_pid = 1
        self.foreground = SimpleNamespace(front=lambda: self.front_pid, bring_back=self._bring_back, name=lambda pid: None)
        self.idle = lambda: time.monotonic() - self.last_input
        # Nobody's hand on the dry desk: the pointer stays put, no key, wheel or button. Your input in the dry run
        # comes through the idle hook (Hand), the input checks' last line.
        self.desk = SimpleNamespace(pointer=lambda: (300.0, 200.0), since=lambda kind: 1e9, left_down=lambda: False)

    def _bring_back(self, pid):
        self.front_pid = pid
        return True

    def front(self):
        return self.front_pid

    async def _pointer_stall(self):
        self.sent += 1
        if self.pointer and self.sent % self.STALL_EVERY == 0:
            await asyncio.sleep(self.STALL)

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
        found = re.search(r"point\(\((\d+), (\d+)\)(?:, window=\d+)?\)", code)
        if found:
            await self._pointer_stall()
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
        return driver_reply(image, (width * self.SCALE, height * self.SCALE), lines, code, window="OSD counter")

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

    SIZE, SCALE = GRID_WINDOW, 2

    async def open_grid(self, name, variant):
        import random

        self.variant, self.rng, self.size, self.resized = variant, random.Random(7), self.SIZE, None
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

    def page_hits(self):
        return self.hits

    async def bring_other(self):
        self.front_pid = 9  # another app's process comes to the front
        return time.monotonic()

    def _shown_lit(self):
        return None if self.lit is None or time.monotonic() < self.grey_until else self.lit

    async def call(self, name, arguments):
        import re

        code = arguments["code"]
        if ".read(" in code:
            await asyncio.sleep(0.25)
            return self._look(code)
        await asyncio.sleep(0.05)
        found = re.search(r"point\(\((\d+), (\d+)\)(?:, window=\d+)?\)", code)
        if found:
            await self._pointer_stall()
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
        layer = {"overlay": GRID_OVERLAY, "dialog": GRID_DIALOG}.get(self.variant)
        over = self.event_at is not None and layer is not None and inside(_box(layer))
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
            if self.variant in ("overlay", "dialog", "resize", "gone") and self.hits == AREA_AFTER \
                    and self.event_at is None:
                self.event_at = self.hits
                if self.variant == "resize":  # the window, smaller: as window.resizeTo does it on the page
                    before = self.size
                    self.size = (before[0] - GRID_SHRINK[0], before[1] - GRID_SHRINK[1])
                    self.resized = [*before, *self.size]
                if self.variant == "gone":  # no lit cell for 4 s, then the next one
                    self.grey_until = time.monotonic() + 4.0
        else:
            self.misses += 1

    def _look(self, code):
        from PIL import Image, ImageDraw, ImageFont

        from openskydive_bridge.window_frames import RULERS

        width, height = self.size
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
            box = _box(GRID_OVERLAY)
            part = image.crop(box)
            image.paste(Image.blend(part, Image.new("RGB", part.size, (0, 0, 0)), 0.45), box[:2])
        if self.event_at is not None and self.variant == "dialog":
            x0, y0, x1, y1 = _box(GRID_DIALOG)
            draw.rectangle(_corners((x0, y0, x1, y1)), fill=(58, 58, 70))
            text("Out of lives", (x0 + x1) // 2, y0 + 40, (255, 255, 255))
            text("Continue for 10 coins?", (x0 + x1) // 2, y0 + 80, (255, 255, 255), 18)
            draw.rectangle(_corners(((x0 + x1) // 2 - 50, y0 + 130, (x0 + x1) // 2 + 50, y0 + 170)),
                           fill=(240, 240, 240))
            text("OK", (x0 + x1) // 2, y0 + 150, (17, 17, 17), 20)
        return driver_reply(image, (width * self.SCALE, height * self.SCALE), lines, code, window=self.title)

    def page_result(self):
        covers = None
        if self.event_at is not None and self.variant in ("overlay", "dialog"):  # as the page measures it
            layer, whole = ((GRID_OVERLAY, GRID_PANEL) if self.variant == "overlay"
                            else (GRID_DIALOG, (0, 0, *self.SIZE)))
            covers = round(layer[2] * layer[3] / (whole[2] * whole[3]), 3)
        return {"variant": self.variant, "hits": self.hits, "wrong": self.wrong, "misses": self.misses,
                "after_event": self.after_event, "twice_hits": self.twice_hits, "event_at": self.event_at,
                "first_ms": self.first, "last_ms": self.last, "covers": covers, "resized": self.resized}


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
    parser.add_argument("--pointer", choices=("on", "off", "both"), default=None,
                        help="the driver's pointer overlay, set in its launch configuration (default: as configured, "
                             "which is on); both: everything with it on, then the clicking scenarios again with it off")


if __name__ == "__main__":
    arguments = common.arguments(__doc__.splitlines()[0], extra)
    common.write_result("click_bench", arguments, asyncio.run(run(arguments)))
