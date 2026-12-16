"""Carries out one ``run_plan`` call: each step asked about, run through the driver and checked, in order.

The desktop it is given does two things, both through the one driver connection:

* ``act(title, code)``: asks the bridge (the same ``authorize`` every ``computer_use`` call goes
  through: the gate, Private mode, pause, your hands on the mouse, Esc) and, once allowed, runs
  the code as a ``computer_use`` call the overlay shows as a step;
* ``read(code)``: asks the bridge too, then reads without a step on the overlay.

Each answers with a ``Reply`` or, when the bridge says no, the note the model is told.

The plan stops at the first step that is refused, fails, does not pass its check, or needs the
user's yes. It runs on the bridge's event loop, so a stop (the run's task cancelled) ends it at
whatever it awaits: a step already sent to the driver finishes there, no later step is sent.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Protocol

from .plan_steps import InvalidStep, Plan, Step, read_code, read_plan, step_code

# How long a check may take to hold, by kind; the tree is read again every POLL seconds until then.
TIMEOUTS = {"tree_text": 2.5, "screen_change": 2.0, "none": 0.0}
POLL = 0.15
SHOWN_TREE = 8000  # characters of the tree given back with a plan that did not finish


@dataclass(frozen=True)
class Reply:
    ok: bool
    text: str


class Desktop(Protocol):
    async def act(self, title: str, code: str) -> Reply | str: ...

    async def read(self, code: str) -> Reply | str: ...


@dataclass
class Outcome:
    """What one plan did: the text for the model, whether the task is finished, and a record per step."""

    text: str
    finished: bool = False
    summary: str = ""
    complete: bool = False  # every step ran and its check held
    records: list[dict] = field(default_factory=list)


class _Stop(Exception):
    """The plan ends here; the message says why."""


class PlanRun:
    def __init__(
        self,
        desktop: Desktop,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        timeouts: dict[str, float] | None = None,
    ):
        self._desktop = desktop
        self._clock = clock
        self._sleep = sleep
        self._timeouts = timeouts or TIMEOUTS
        self._tree: str | None = None  # the app's tree as last read, the base a screen_change is seen against
        self._fresh = False  # whether that tree was read after the last step

    async def __call__(self, arguments: object) -> Outcome:
        try:
            plan = await self._plan(arguments)
        except InvalidStep as error:
            return Outcome(f"Not run: {error}. Nothing was done.")
        except _Stop as stop:
            return Outcome(f"Not run: {stop}. Nothing was done.")
        records: list[dict] = []
        lines: list[str] = []
        end = ""
        for number, step in enumerate(plan.steps, 1):
            try:
                lines.append(f"{number}. {step.title} -> " + await self._step(plan.app, step, records))
            except _Stop as stop:
                lines.append(f"{number}. {step.title} -> {stop}")
                end = f"Steps after {number} were not run." if number < len(plan.steps) else ""
                break
        else:
            return await self._ran_all(plan, lines, records)
        return Outcome(await self._report(plan.app, lines, end or plan.cut), records=records)

    async def _plan(self, arguments: object) -> Plan:
        plan = read_plan(arguments, None)
        if any(s.element is not None or s.expect.kind == "screen_change" for s in plan.steps):
            # Element numbers and labels are checked against the app's tree as it is now.
            self._tree = await self._read(plan.app)
            self._fresh = True
            plan = read_plan(arguments, self._tree)
        return plan

    async def _ran_all(self, plan: Plan, lines: list[str], records: list[dict]) -> Outcome:
        last = plan.steps[-1]
        if plan.cut:
            return Outcome(await self._report(plan.app, lines, plan.cut), records=records)
        if plan.done and last.expect.kind == "tree_text":
            text = "\n".join(lines) + "\nAll steps ran and their checks held. The task is done."
            return Outcome(text, finished=True, summary=plan.summary, complete=True, records=records)
        note = "" if not plan.done else " `done` was not used: only a tree_text check on the last step proves it."
        text = await self._report(plan.app, lines, "All steps ran and their checks held." + note)
        return Outcome(text, complete=True, records=records)

    async def _step(self, app: str, step: Step, records: list[dict]) -> str:
        record: dict = {"kind": step.kind, "expect": step.expect.kind}
        records.append(record)
        why = step.risk()
        if why is not None:
            record["result"] = "held"
            raise _Stop(f"not run: it is risky ({why}). Do it with computer_use, where the user is asked first.")
        started = self._clock()
        if step.kind == "wait":
            await self._sleep(step.seconds)
            reply = Reply(True, "")
        else:
            reply = await self._desktop.act(step.title, step_code(app, step))
        record["execute_ms"] = round((self._clock() - started) * 1000, 1)
        if isinstance(reply, str):
            record["result"] = "refused"
            raise _Stop(reply)
        self._fresh = False
        if not reply.ok:
            record["result"] = "failed"
            raise _Stop(f"failed: {_short(reply.text)}")
        started = self._clock()
        held, detail = await self._check(app, step, reply)
        record.update(check_ms=round((self._clock() - started) * 1000, 1), result="ok" if held else "check failed")
        if not held:
            raise _Stop(f"ran, but the check failed: {detail}")
        return f"ok: {detail} (run {record['execute_ms']:.0f} ms, check {record['check_ms']:.0f} ms)"

    async def _check(self, app: str, step: Step, reply: Reply) -> tuple[bool, str]:
        expect = step.expect
        if expect.kind == "none":
            return True, "nothing to check"
        if expect.kind == "tree_text" and expect.text in reply.text:
            return True, f"the app shows {expect.text!r}"
        before = self._tree
        deadline = self._clock() + self._timeouts[expect.kind]
        while True:
            tree = await self._read(app)
            self._tree, self._fresh = tree, True
            if expect.kind == "tree_text" and expect.text in tree:
                return True, f"the app shows {expect.text!r}"
            if expect.kind == "screen_change" and before is not None and _body(tree) != _body(before):
                return True, "the app changed"
            if self._clock() >= deadline:
                break
            await self._sleep(POLL)
        if expect.kind == "screen_change" and before is None:
            return False, "there was no earlier tree to compare with"
        return False, f"{expect.describe()} did not hold within {self._timeouts[expect.kind]:g} s"

    async def _read(self, app: str) -> str:
        reply = await self._desktop.read(read_code(app))
        if isinstance(reply, str):
            raise _Stop(reply)
        if not reply.ok:
            raise _Stop(f"could not read {app}: {_short(reply.text)}")
        return reply.text

    async def _report(self, app: str, lines: list[str], end: str) -> str:
        """What ran, why it ended, and the app's tree now, so the model can go on without a turn of its own."""
        text = "\n".join([*lines, end] if end else lines)
        try:
            tree = self._tree if self._fresh and self._tree is not None else await self._read(app)
        except _Stop as stop:
            return f"{text}\n\n(The app could not be read again: {stop}.)"
        shown = tree if len(tree) <= SHOWN_TREE else tree[:SHOWN_TREE] + "\n... (cut; read the app for the rest)"
        return f"{text}\n\nThe app now:\n{shown}"


def _body(tree: str) -> str:
    """A tree without the lines that say how it was read, which change on every read."""
    return "\n".join(line for line in tree.splitlines() if not line.startswith(("Tree:", "AX:")))


def _short(text: str, limit: int = 600) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class PlanState:
    """What the rest of a reply's tool calls must know about the plans before them in it."""

    halted: str | None = None  # why the reply's later calls are not run
    finished: str | None = None  # the summary, once a plan finished the task

    def blocked(self) -> str | None:
        if self.finished is not None:
            return "Not run: the task is already done."
        if self.halted is not None:
            return f"Not run: {self.halted}. Look at its result first."
        return None

    def ran(self, outcome: Outcome) -> None:
        if outcome.finished:
            self.finished = outcome.summary or "Done"
        elif not outcome.complete:
            self.halted = "an earlier run_plan in this reply stopped before its end"
