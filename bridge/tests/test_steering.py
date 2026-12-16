"""New instructions for a running jiuwen run: into the invoke's queue, or kept for the next turn."""

import asyncio

from openskydive_bridge.steering import Steering


def test_nothing_is_taken_with_no_run_going():
    steering = Steering()
    assert steering.push("Use 9") is False and not steering.pending()


def test_an_instruction_goes_to_the_invokes_queue():
    steering, queue = Steering(), asyncio.Queue()
    steering.started()
    steering.bind(queue)
    assert steering.push("Use 9") and steering.pending()
    assert queue.get_nowait() == "Use 9" and not steering.pending()


def test_what_an_invoke_left_queued_is_the_next_turn():
    steering, queue = Steering(), asyncio.Queue()
    steering.started()
    steering.bind(queue)
    steering.push("Use 9")
    steering.unbind()
    steering.push("And then 8")  # between invokes
    assert steering.pending() and steering.take() == ["Use 9", "And then 8"]
    assert steering.take() == []


def test_a_run_that_ended_forgets_its_instructions():
    steering = Steering()
    steering.started()
    steering.push("Use 9")
    steering.ended()
    assert not steering.pending() and steering.push("Late") is False


def test_an_instruction_from_before_the_invoke_goes_to_its_queue_when_bound():
    """(review 2, item 1) It came while the run started (the driver connecting): the invoke reads it first,
    and until then nothing counts it as unread by this invoke's model."""
    steering, queue = Steering(), asyncio.Queue()
    steering.started()
    assert steering.push("Use 9")
    steering.bind(queue)
    assert queue.get_nowait() == "Use 9" and not steering.pending()
