"""One run_plan call: steps asked about and run in order, checked, and stopped at the first that does not go."""

import asyncio
import time

from openskydive_bridge.plan_runner import Outcome, PlanRun, PlanState, Reply

TREE = 'Window 1: "Calculator"; computer.app(\'Calculator\').read(window=1).\nTree: full\n\t88 text "{display}"\n' \
       "\t93 7 | 94 8 | 95 9 | 96 multiply\n\t104 add | 108 equals\n"


class Calculator:
    """A desktop whose Calculator shows what was pressed; reads and steps are recorded in order."""

    def __init__(self, refuse: dict[str, str] | None = None, fail: set[str] | None = None, stuck: bool = False):
        self.display = "0"
        self.log: list[tuple[str, str]] = []
        self.refuse = refuse or {}
        self.fail = fail or set()
        self.stuck = stuck  # presses do nothing on screen

    def tree(self) -> str:
        return TREE.format(display=self.display)

    async def act(self, title: str, code: str):
        self.log.append(("act", code))
        if title in self.refuse:
            return self.refuse[title]
        if title in self.fail:
            return Reply(False, "ComputerUseError: element_unavailable")
        if not self.stuck:
            for number, key in ((93, "7"), (94, "8"), (95, "9")):
                if f".element({number})." in code:
                    self.display = key if self.display == "0" else self.display + key
        return Reply(True, "Action #1 dispatched.")

    async def read(self, code: str):
        self.log.append(("read", code))
        return Reply(True, self.tree())


def press(number: int, label: str, shows: str | None = None, **extra) -> dict:
    # The display's own line: a bare "7" is in the tree as the key's label whatever the display shows.
    expect = {"kind": "tree_text", "text": f'text "{shows}"'} if shows else {"kind": "none"}
    return {"kind": "click", "title": f"Press {label}", "element": number, "label": label, "expect": expect, **extra}


def plan(*steps, **extra) -> dict:
    return {"app": "Calculator", "steps": list(steps), **extra}


async def instant(seconds: float) -> None:
    await asyncio.sleep(0)


def runner(desktop, **kwargs) -> PlanRun:
    return PlanRun(desktop, sleep=instant, **kwargs)


async def test_the_steps_run_in_order_and_each_check_holds():
    desktop = Calculator()
    outcome = await runner(desktop)(plan(press(93, "7", "7"), press(94, "8", "78")))
    assert outcome.complete and not outcome.finished
    assert [kind for kind, _ in desktop.log] == ["read", "act", "read", "act", "read"]
    assert 'computer.app("Calculator").element(93).click()' in desktop.log[1][1]
    assert "1. Press 7 -> ok: the app shows 'text \"7\"'" in outcome.text
    assert "The app now:" in outcome.text and '"78"' in outcome.text
    assert [r["result"] for r in outcome.records] == ["ok", "ok"]
    assert all("execute_ms" in r and "check_ms" in r for r in outcome.records)


async def test_a_failed_check_skips_every_later_step():
    desktop = Calculator(stuck=True)
    outcome = await runner(desktop, timeouts={"tree_text": 0.05, "screen_change": 0.05, "none": 0})(
        plan(press(93, "7", "7"), press(94, "8", "78"), press(95, "9", "789")))
    assert not outcome.complete and not outcome.finished
    assert sum(1 for kind, _ in desktop.log if kind == "act") == 1
    assert "1. Press 7 -> ran, but the check failed: tree shows 'text \"7\"' did not hold" in outcome.text
    assert "Steps after 1 were not run." in outcome.text


async def test_a_refused_step_is_not_run_and_ends_the_plan():
    note = "Not run: the user chose Skip. Do something else, or finish."
    desktop = Calculator(refuse={"Press 8": note})
    outcome = await runner(desktop)(plan(press(93, "7"), press(94, "8"), press(95, "9")))
    acts = [code for kind, code in desktop.log if kind == "act"]
    assert len(acts) == 2 and desktop.display == "7"
    assert f"2. Press 8 -> {note}" in outcome.text and "Steps after 2 were not run." in outcome.text


async def test_a_driver_failure_ends_the_plan():
    desktop = Calculator(fail={"Press 7"})
    outcome = await runner(desktop)(plan(press(93, "7"), press(94, "8")))
    assert "1. Press 7 -> failed: ComputerUseError: element_unavailable" in outcome.text
    assert sum(1 for kind, _ in desktop.log if kind == "act") == 1


async def test_a_risky_step_is_held_and_the_steps_before_it_run():
    desktop = Calculator()
    outcome = await runner(desktop)(plan(press(93, "7"), press(108, "equals", risky=True), press(94, "8")))
    acts = [code for kind, code in desktop.log if kind == "act"]
    assert len(acts) == 1
    assert "2. Press equals -> not run: it is risky (marked risky)" in outcome.text
    assert outcome.records[-1]["result"] == "held"


async def test_a_risky_chord_is_held_even_unmarked():
    desktop = Calculator()
    outcome = await runner(desktop)(plan({"kind": "key", "title": "Quit", "text": "cmd+q", "expect": {"kind": "none"}}))
    assert not [k for k, _ in desktop.log if k == "act"]
    assert "risky (key super+q quits the app)" in outcome.text


async def test_done_finishes_the_task_when_the_last_check_proves_it():
    desktop = Calculator()
    outcome = await runner(desktop)(plan(press(93, "7", "7"), press(94, "8", "78"), done=True, summary="It shows 78."))
    assert outcome.finished and outcome.summary == "It shows 78."
    assert "The task is done." in outcome.text


async def test_done_without_a_tree_text_check_does_not_finish():
    outcome = await runner(Calculator())(plan(press(93, "7", "7"), press(94, "8"), done=True))
    assert outcome.complete and not outcome.finished
    assert "`done` was not used" in outcome.text


async def test_an_invalid_step_runs_nothing_after_it():
    desktop = Calculator()
    outcome = await runner(desktop)(plan(press(93, "7"), press(94, "7"), press(95, "9"), done=True))
    assert [code for kind, code in desktop.log if kind == "act"] == ['computer.app("Calculator").element(93).click()']
    assert "step 2 was invalid" in outcome.text and not outcome.finished


async def test_a_plan_with_nothing_valid_does_nothing():
    desktop = Calculator()
    outcome = await runner(desktop)(plan(press(94, "7")))
    assert outcome == Outcome(outcome.text) and outcome.text.startswith("Not run: step 1 was invalid")
    assert [kind for kind, _ in desktop.log] == ["read"]


async def test_a_check_waits_for_a_slow_app_and_reads_again():
    class Slow(Calculator):
        reads = 0

        async def read(self, code):
            self.reads += 1
            if self.reads == 2:  # the first read after the press still shows the old value
                return Reply(True, TREE.format(display="0"))
            return await super().read(code)

    desktop = Slow()
    outcome = await runner(desktop)(plan(press(93, "7", "7")))
    assert outcome.complete and desktop.reads == 3


async def test_screen_change_compares_the_tree_with_the_one_before_the_step():
    desktop = Calculator()
    changed = await runner(desktop)(plan({**press(93, "7"), "expect": {"kind": "screen_change"}}))
    assert changed.complete and "the app changed" in changed.text
    still = await runner(Calculator(stuck=True), timeouts={"tree_text": 0, "screen_change": 0.05, "none": 0})(
        plan({**press(93, "7"), "expect": {"kind": "screen_change"}}))
    assert not still.complete and "screen_change did not hold" in still.text


async def test_a_refused_read_runs_nothing():
    class Private(Calculator):
        async def read(self, code):
            return "Not run: Private mode shares only \"Notes\"."

    desktop = Private()
    outcome = await runner(desktop)(plan(press(93, "7")))
    assert outcome.text.startswith("Not run: Not run: Private mode") and not desktop.log


async def test_a_stop_during_a_step_sends_no_later_step():
    class Slow(Calculator):
        async def act(self, title, code):
            self.log.append(("act", code))
            await asyncio.sleep(5)
            return Reply(True, "")

    desktop = Slow()
    run = asyncio.create_task(PlanRun(desktop)(plan(press(93, "7"), press(94, "8"))))
    await asyncio.sleep(0.1)
    started = time.monotonic()
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    assert time.monotonic() - started < 1.0
    assert run.cancelled()
    assert [kind for kind, _ in desktop.log] == ["read", "act"]


async def test_a_wait_step_waits_and_a_stop_ends_it():
    desktop = Calculator()
    run = asyncio.create_task(PlanRun(desktop)(plan(
        {"kind": "wait", "title": "Wait", "seconds": 10, "expect": {"kind": "none"}}, press(93, "7"))))
    await asyncio.sleep(0.1)
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    assert run.cancelled() and not [k for k, _ in desktop.log if k == "act"]


def test_the_plan_state_blocks_the_rest_of_a_reply_and_everything_after_done():
    state = PlanState()
    assert state.blocked() is None
    state.ran(Outcome("ok", complete=True))
    assert state.blocked() is None
    state.ran(Outcome("stopped"))
    assert "stopped before its end" in state.blocked()
    state.halted = None
    state.ran(Outcome("done", finished=True, summary="Done: 78", complete=True))
    assert state.finished == "Done: 78" and state.blocked() == "Not run: the task is already done."
