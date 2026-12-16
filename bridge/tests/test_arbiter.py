"""The arbiter: one state for pause, resume and stop, whichever source sends the signal."""

import asyncio

import pytest

from openskydive_bridge.arbiter import (
    Action,
    Arbiter,
    Signal,
    pause_button,
    resume_button,
    stop,
    user_input,
)


def started(confirming=lambda: False):
    said = []
    resumed = []
    arbiter = Arbiter(confirming=confirming)
    arbiter.begin(lambda kind, **fields: said.append((kind, fields)), on_resume=lambda: resumed.append(1))
    return arbiter, said, resumed


def test_a_new_run_is_free():
    arbiter, said, _ = started()
    assert arbiter.free and not arbiter.paused and said == []


def test_a_pause_holds_and_says_why_once():
    arbiter, said, _ = started()
    assert arbiter.signal(pause_button("Paused"))
    assert not arbiter.signal(pause_button("Paused"))
    assert not arbiter.signal(user_input("Paused: you used the mouse or keyboard"))
    assert said == [("paused", {"reason": "Paused", "resumable": True})]
    assert arbiter.paused and not arbiter.free


def test_nothing_happens_when_no_run_is_going():
    arbiter, said, _ = started()
    assert not arbiter.signal(pause_button("Paused"), running=False)
    assert not arbiter.signal(resume_button(), running=False)
    assert said == []


def test_your_input_during_a_question_does_not_pause():
    arbiter, said, _ = started(confirming=lambda: True)
    assert not arbiter.signal(user_input("moved"))
    assert said == [] and arbiter.free
    # The pause button still works while a question is open.
    assert arbiter.signal(pause_button("Paused"))


def test_resume_clears_a_hold_no_stronger_than_itself_and_says_resumed():
    arbiter, said, resumed = started()
    assert not arbiter.signal(resume_button())  # nothing to resume
    arbiter.signal(user_input("moved"))
    assert arbiter.signal(resume_button())
    assert said[-1] == ("resumed", {}) and resumed == [1] and arbiter.free
    stronger = Signal("future_source", Action.PAUSE, 90, "Held")
    arbiter.signal(stronger)
    assert not arbiter.signal(resume_button()) and arbiter.paused


def test_a_stop_is_final_for_the_run_and_a_new_run_starts_free():
    arbiter, said, _ = started()
    arbiter.signal(stop())
    assert not arbiter.free
    assert not arbiter.signal(pause_button("Paused")) and not arbiter.signal(resume_button())
    arbiter.begin(lambda kind, **fields: None)
    assert arbiter.free


def test_a_new_run_does_not_inherit_a_pause():
    arbiter, _, _ = started()
    arbiter.signal(pause_button("Paused"))
    arbiter.begin(lambda kind, **fields: None)
    assert arbiter.free


def test_each_hold_moves_the_epoch_on():
    arbiter, _, _ = started()
    first = arbiter.epoch
    arbiter.signal(pause_button("Paused"))
    arbiter.signal(resume_button())
    assert arbiter.epoch == first + 1
    arbiter.signal(stop())
    assert arbiter.epoch == first + 2


async def test_admit_waits_for_resume():
    arbiter, _, _ = started()
    await asyncio.wait_for(arbiter.admit(), 0.1)
    arbiter.signal(pause_button("Paused"))
    waiting = asyncio.create_task(arbiter.admit())
    await asyncio.sleep(0.01)
    assert not waiting.done()
    arbiter.signal(resume_button())
    await asyncio.wait_for(waiting, 0.1)


async def test_nothing_is_admitted_after_a_stop():
    arbiter, _, _ = started()
    arbiter.signal(stop())
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(arbiter.admit(), 0.05)


def test_a_new_instruction_goes_to_the_agent_and_holds_nothing():
    from openskydive_bridge.arbiter import new_instruction

    taken = []
    arbiter = Arbiter()
    arbiter.begin(lambda kind, **fields: None, steer=lambda text: taken.append(text) or True)
    assert arbiter.signal(new_instruction("Use 9")) and taken == ["Use 9"] and arbiter.free
    arbiter.signal(pause_button("Paused"))
    assert arbiter.signal(new_instruction("Use 8")) and arbiter.paused  # taken while paused; still paused
    arbiter.signal(stop())
    assert not arbiter.signal(new_instruction("Late")) and taken == ["Use 9", "Use 8"]


def test_an_agent_that_cannot_take_one_says_no():
    from openskydive_bridge.arbiter import new_instruction

    arbiter = Arbiter()
    arbiter.begin(lambda kind, **fields: None)
    assert not arbiter.signal(new_instruction("Use 9"))
    arbiter.begin(lambda kind, **fields: None, steer=lambda text: False)
    assert not arbiter.signal(new_instruction("Use 9"))


async def test_a_waiter_is_not_let_through_by_a_resume_undone_in_the_same_tick():
    """(review 1, item 11) Paused again before the waiter woke: it keeps waiting."""
    arbiter = Arbiter(confirming=lambda: False)
    arbiter.begin(lambda *a, **k: None)
    arbiter.signal(pause_button("Paused"))
    waiter = asyncio.ensure_future(arbiter.admit())
    await asyncio.sleep(0)
    arbiter.signal(resume_button())
    arbiter.signal(pause_button("Paused"))
    await asyncio.sleep(0.01)
    assert not waiter.done()
    arbiter.signal(resume_button())
    await asyncio.wait_for(waiter, 1)
