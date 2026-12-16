"""When your own mouse or keyboard should pause the agent, and when it should not."""

from openskydive_bridge.hands_off import ACTIVE_WITHIN, CHAIN, GRACE, OWN_SLACK, HandsOff


class Desk:
    """A clock and the time of the last input, both set by the test."""

    def __init__(self):
        self.now = 100.0
        self.last_input: float | None = 0.0

    def clock(self) -> float:
        return self.now

    def idle(self) -> float | None:
        return None if self.last_input is None else self.now - self.last_input


def watching(desk: Desk) -> HandsOff:
    hands = HandsOff(desk.idle, desk.clock)
    hands.started()
    return hands


def test_no_input_lately_means_you_are_not_using_the_desktop():
    desk = Desk()
    hands = watching(desk)
    desk.now += 10
    assert not hands.user_active()


def test_moving_the_mouse_just_before_a_step_means_you_are():
    desk = Desk()
    hands = watching(desk)
    desk.now += 10
    desk.last_input = desk.now - 1
    assert hands.user_active()


def test_input_older_than_the_window_does_not_count():
    desk = Desk()
    hands = watching(desk)
    desk.now += 10
    desk.last_input = desk.now - ACTIVE_WITHIN - 0.1
    assert not hands.user_active()


def test_typing_the_task_and_pressing_enter_does_not_count():
    desk = Desk()
    desk.last_input = desk.now - 0.05
    hands = watching(desk)
    desk.now += 1.0
    assert not hands.user_active()


def test_input_just_after_the_start_is_still_part_of_sending_it():
    desk = Desk()
    hands = watching(desk)
    desk.last_input = desk.now + CHAIN - 0.1  # the release of the key that sent it
    desk.now += GRACE
    assert not hands.user_active()


def test_pressing_resume_does_not_pause_again():
    desk = Desk()
    hands = watching(desk)
    desk.now += 10
    desk.last_input = desk.now
    hands.started()
    desk.now += 0.5
    assert not hands.user_active()


def test_the_agents_own_clicks_do_not_count():
    desk = Desk()
    hands = watching(desk)
    desk.now += 10
    hands.acting()
    desk.last_input = desk.now + 0.2
    desk.now += 0.4
    hands.acted()
    desk.now += 1.0
    assert not hands.user_active()


def test_input_after_the_agents_click_is_yours():
    desk = Desk()
    hands = watching(desk)
    desk.now += 10
    hands.acting()
    desk.now += 0.4
    hands.acted()
    desk.now += 1.5
    desk.last_input = desk.now - 0.2
    assert hands.user_active()


def test_without_a_way_to_tell_it_never_pauses():
    desk = Desk()
    desk.last_input = None
    hands = watching(desk)
    desk.now += 10
    assert not hands.user_active()
    assert not HandsOff(None, desk.clock).user_active()


def test_input_while_the_agent_is_still_clicking_is_the_agents():
    desk = Desk()
    hands = watching(desk)
    desk.now += 10
    hands.acting()
    desk.now += 0.3
    desk.last_input = desk.now
    assert not hands.user_active()


# ---- the agent's earlier steps (live QA, form task: paused after Submit with nobody at the desk) ----


def test_input_from_the_step_before_the_last_one_is_still_the_agents():
    # Measured (live QA run 7, r2): the last input fell inside the step that filled the form; then
    # "Submit" (a click that adds no input the desktop counts) ended 2.68 s after that input, and the
    # next check, with that input under ACTIVE_WITHIN old, saw only Submit's span and paused.
    desk = Desk()
    hands = watching(desk)
    desk.now = 1000.0
    hands.acting()                       # fill the name, pick Banana, light the star
    desk.last_input = 1000.49
    desk.now = 1001.29
    hands.acted()
    desk.now = 1002.60
    hands.acting()                       # submit: no input the desktop counts
    desk.now = 1003.10
    hands.acted()
    desk.now = 1003.17                   # 2.68 s after the input
    assert desk.now - desk.last_input < ACTIVE_WITHIN
    assert not hands.user_active()


def test_input_between_the_agents_steps_is_still_yours():
    desk = Desk()
    hands = watching(desk)
    desk.now = 1000.0
    hands.acting()
    desk.now = 1001.0
    hands.acted()
    desk.now = 1003.0
    hands.acting()
    desk.now = 1003.5
    hands.acted()
    for at in (1001.0 + OWN_SLACK + 0.05, 1003.0 - OWN_SLACK - 0.05, 1003.5 + OWN_SLACK + 0.05):
        desk.last_input = at
        desk.now = max(at, 1003.5) + 0.2
        assert hands.user_active(), at
    for at in (1000.0 - OWN_SLACK, 1001.0 + OWN_SLACK, 1003.0 - OWN_SLACK, 1003.5 + OWN_SLACK):
        desk.last_input = at
        desk.now = 1004.2
        assert not hands.user_active(), at


def test_spans_too_old_to_matter_are_forgotten():
    desk = Desk()
    hands = watching(desk)
    for start in (1000.0, 1001.0, 1002.0):
        desk.now = start
        hands.acting()
        desk.now = start + 0.3
        hands.acted()
    assert len(hands._own) == 3
    desk.now = 1002.3 + OWN_SLACK + ACTIVE_WITHIN - 0.01  # the last span can still hold counted input
    hands.user_active()
    assert hands._own == [(1002.0, 1002.3)]
    desk.now += 0.02
    hands.user_active()
    assert hands._own == []



def test_a_press_a_second_after_the_start_is_yours():
    """(desktop 12-16 22:23) Warm, the first step came 1.2 s after the start; a key pressed 0.7 s later,
    while the model was thinking, fell in a 2 s grace and paused nothing."""
    desk = Desk()
    hands = watching(desk)
    desk.now += 1.0
    desk.last_input = desk.now
    assert hands.user_active()


def test_input_that_follows_on_from_the_start_is_not_yours_however_long_it_goes_on_within_the_grace():
    """(review 6, A) The release of the key that sent the task, then the pointer moving off: each look sees
    the latest input, each within CHAIN of the one before, so none of it counts until GRACE is over."""
    desk = Desk()
    hands = watching(desk)
    for _ in range(18):
        desk.now += 0.1
        desk.last_input = desk.now
        hands.observe()
        assert not hands.user_active()
    assert desk.now - 1000.0 < GRACE


def test_a_press_alone_after_a_gap_is_yours_even_inside_the_grace():
    """(review 6, A) A key pressed 1.95 s after the start, with nothing pressed since 0.2 s: it does not
    follow on from the press that started the task."""
    desk = Desk()
    hands = watching(desk)
    desk.now += 0.2
    desk.last_input = desk.now  # the release of the Enter that sent the task
    hands.observe()
    assert not hands.user_active()
    desk.now += 1.75
    desk.last_input = desk.now
    assert desk.now - 1000.0 < GRACE
    assert hands.user_active()
