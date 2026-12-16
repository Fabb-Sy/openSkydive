"""c) watch_and_click on the real desktop: TAKES YOUR MOUSE AND THE FRONT, about 4 minutes plus model loading.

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

Usage: bridge/.venv/bin/python qa/local-model/click_bench.py --real   (or --dry-run)
"""

import asyncio
import base64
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
                asked.append(dict(event.fields))
                confirmations.answer(event.fields["id"], allow)

        run = Run("t1", emit)
        arbiter = Arbiter(lambda: confirmations.waiting)
        arbiter.begin(run.say)
        authorizer = Authorizer(run, Gate("act", EveryApp(), confirm=False), confirmations, arbiter,
                                on_refused=lambda title, code: None, foreground=desk.foreground)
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


def page_rate(page: dict) -> float | None:
    count, first, last = page.get("count") or 0, page.get("first_ms"), page.get("last_ms")
    if count < 2 or first is None or last is None or last <= first:
        return None
    return round((count - 1) / (last - first) * 60000, 1)


async def run(args) -> dict:
    if args.dry_run:
        from locate_bench import DryModel

        backend, desk = DryModel(), DryDesk()
        seconds = args.seconds or 3
    else:
        from locate_bench import ready
        from openskydive_bridge.locate_model import choose

        why = ready()
        if why is not None:
            return {"measured": {"not_ready": why}, "checks": {"ready": common.check(False, why)}}
        backend = choose(os.environ)
        backend.load()
        desk = RealDesk(await common.real_driver())
        seconds = args.seconds or PAGE_SECONDS
    results = {}
    try:
        results["refuse"] = await scenario(desk, backend, "refuse", False, {})
        results["bench"] = await scenario(desk, backend, "bench", True, {"max_seconds": seconds, "max_clicks": 1000})
        results["changed"] = await scenario(desk, backend, "changed", True, {"max_seconds": 30}, change_after=AFTER)
        results["moved"] = await scenario(desk, backend, "moved", True, {"max_seconds": 30}, move_after=AFTER)
        results["stop"] = await scenario(desk, backend, "stop", True, {"max_seconds": 30}, stop_after)
        results["user_input"] = await scenario(desk, backend, "user_input", True, {"max_seconds": 30},
                                               move_after(desk))
        results["limit_clicks"] = await scenario(desk, backend, "limit_clicks", True, {"max_clicks": 20})
        results["limit_seconds"] = await scenario(desk, backend, "limit_seconds", True, {"max_seconds": 3})
    finally:
        await desk.done()
    checks = judge(results)
    for result in results.values():
        result.pop("spans", None)
    return {"measured": {"scenarios": results, "bench_seconds": seconds}, "checks": checks}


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
        import contextlib
        import io
        import struct
        from io import BytesIO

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
        out = BytesIO()
        image.save(out, "PNG")
        header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width * self.SCALE,
                                                                                         height * self.SCALE)
        observation = SimpleNamespace(screenshot=header, visual=SimpleNamespace(elements=tuple(lines), detail=""))
        computer = SimpleNamespace(app=lambda selector: SimpleNamespace(read=lambda **options: observation))
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            exec(code, {"computer": computer})  # noqa: S102 - the bridge's own read code, as the driver runs it
        caption = (f"Image 1.1\nImage: window {image.width}x{image.height} px\n"
                   "Window state (independent samples during capture): onScreen=true; ownerForeground=true.\n")
        return SimpleNamespace(isError=False, content=[
            SimpleNamespace(type="text", text=caption + printed.getvalue()),
            SimpleNamespace(type="image", data=base64.b64encode(out.getvalue()).decode())])

    async def move(self, step):
        self.last_input = time.monotonic()

    def page_result(self):
        return {"count": self.count, "misses": self.misses, "first_ms": self.first, "last_ms": self.last,
                "label": self.label, "left": self.left}

    async def close(self):
        return

    async def done(self):
        return


def extra(parser):
    parser.add_argument("--seconds", type=int, default=None,
                        help=f"how long the bench scenario clicks (default {PAGE_SECONDS}; dry run 3)")


if __name__ == "__main__":
    arguments = common.arguments(__doc__.splitlines()[0], extra)
    common.write_result("click_bench", arguments, asyncio.run(run(arguments)))
