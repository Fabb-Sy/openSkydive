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


def test_the_app_is_told_once_the_model_has_every_instruction():
    steering, queue, read = Steering(), asyncio.Queue(), []
    steering.on_read = lambda: read.append(True)
    steering.started()
    steering.bind(queue)
    steering.model_call()
    assert read == []  # nothing pushed yet
    steering.push("Use 9")
    steering.model_call()  # the framework has not taken it off the queue: not read yet
    assert read == []
    queue.get_nowait()  # taken before the next model call
    steering.model_call()
    steering.model_call()
    assert read == [True]


def test_an_instruction_left_for_the_next_turn_is_read_at_its_first_model_call():
    steering, queue, read = Steering(), asyncio.Queue(), []
    steering.on_read = lambda: read.append(True)
    steering.started()
    steering.push("Use 9")  # before any invoke bound a queue
    assert steering.take() == ["Use 9"]  # becomes the next turn's query
    steering.model_call()
    assert read == [True]


def test_a_run_that_ended_reports_nothing_read():
    steering, read = Steering(), []
    steering.on_read = lambda: read.append(True)
    steering.started()
    steering.push("Use 9")
    steering.ended()
    steering.model_call()
    assert read == []


def test_a_run_with_nothing_left_to_read_takes_no_more():
    steering = Steering()
    steering.started()
    assert steering.push("Use 9") and steering.take() == ["Use 9"]
    assert steering.push("And then 8")  # still the run's: the next turn reads it
    assert steering.take() == ["And then 8"]
    assert steering.take() == [] and not steering.push("Too late")
