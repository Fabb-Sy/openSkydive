"""watch_and_click's "same control" rules on synthetic windows delivered with rulers from a 2x capture.

The pairs of review round 3 (N1) that a 25 px look alone let through must stop here; the same
control, hovered, redrawn or pointed at elsewhere inside it, must not.
"""

import pytest

from openskydive_bridge.pixels import decode
from openskydive_bridge.same_control import ICON, control, differs, seen

from .control_scenes import SCALE, Button, Icon, Text, page, window


def view(scene):
    found = seen(scene.frame, decode(scene.frame.data), scene.found)
    assert not isinstance(found, str), found
    return found


def kept(scene, name):
    taken = control(view(scene), *scene.centres[name])
    assert not isinstance(taken, str), taken
    return taken


def why(first, later, name, point=None):
    measured: dict = {}
    return differs(kept(first, name), view(later), *(point or later.centres[name]), measured)


def test_the_same_control_again_is_the_same():
    first = page(Button("Next", 150, 200))
    assert why(first, page(Button("Next", 150, 200)), "Next") is None
    hovered = page(Button("Next", 150, 200, fill=(236, 236, 240)))
    assert why(first, hovered, "Next") is None
    x, y = first.centres["Next"]
    assert why(first, first, "Next", (x - 8, y + 2)) is None  # the model's point a little off, still on its text


@pytest.mark.parametrize("before, after", [
    ("Follow", "Unfollow"), ("Install", "Uninstall"), ("Subscribe", "Unsubscribe"), ("Lock", "Unlock"),
    ("Save", "Save As"), ("Delete", "Delete All"), ("Accept", "Accept All"), ("Mute", "Unmute"),
])
def test_a_button_whose_words_changed_in_place_stops_it(before, after):
    found = why(page(Button(before, 150, 200)), page(Button(after, 150, 200)), before,
                page(Button(after, 150, 200)).centres[after])
    assert found is not None and after.lower() in found.lower()


def test_a_control_that_moved_within_the_window_stops_it():
    first = page(Button("Next", 150, 200))
    moved = page(Button("Next", 150, 240))
    assert "off the control" in why(first, moved, "Next")


def test_a_row_that_moved_into_the_deleted_ones_place_stops_it():
    def rows(names):
        items = []
        for i, name in enumerate(names):
            items += [Text(name, 120, 120 + 30 * i), Icon(f"delete {i}", 300, 110 + 30 * i)]
        return window(items)

    first = rows(["Apple", "Banana", "Cherry"])
    later = rows(["Banana", "Cherry"])  # Apple deleted: Banana's delete mark is where Apple's was
    assert "beside it" in why(first, later, "delete 0")


def test_the_same_button_on_the_next_page_of_a_wizard_stops_it():
    first = page(Button("Next", 150, 200))
    later = page(Button("Next", 150, 200), body=("Choose where to install it.", "Pick a folder with space."))
    assert "most of the window" in why(first, later, "Next")


def test_a_game_whose_score_changes_keeps_its_button():
    def game(score):
        return window([Text("Score", 80, 40), Text(str(score), 140, 40), Text("Level 1", 300, 40),
                       Text("Best 120", 300, 70), Button("Tap", 150, 200)])

    assert why(game(10), game(11), "Tap") is None


def test_a_counter_beside_its_button_keeps_counting():
    def counter(value):
        return window([Text("Likes", 120, 214), Text(str(value), 160, 214), Button("+", 200, 200, w=40)])

    assert why(counter(9), counter(10), "+") is None


def test_a_dialog_whose_one_line_changed_stops_it():
    first = window([Text("Delete file A?", 200, 60), Button("Delete", 150, 200)])
    later = window([Text("Delete file B?", 200, 60), Button("Delete", 150, 200)])
    assert "most of the window" in why(first, later, "Delete")


def test_a_pressed_button_stops_it_by_its_look():
    first = page(Button("Next", 150, 200))
    assert "no longer looks the same" in why(first, page(Button("Next", 150, 200, fill=(190, 190, 196))), "Next")


def test_a_flat_target_that_moves_is_not_followed():
    """A game's lit cell: no text, and the next one is elsewhere: it is not the same control."""
    first = window([Text("Score 3", 60, 30), Icon("cell", 100, 100, (255, 204, 0), 40)])
    later = window([Text("Score 3", 60, 30), Icon("cell", 220, 160, (255, 204, 0), 40)])
    assert "off the control" in why(first, later, "cell")
    taken = kept(first, "cell")
    assert taken.text == "" and taken.box[2] - taken.box[0] <= ICON // SCALE + 1


def test_a_resized_window_stops_it():
    first = page(Button("Next", 150, 200))
    assert "changed size" in why(first, page(Button("Next", 150, 200), size=(420, 300)), "Next")


def test_without_text_recognition_there_is_no_control_to_hold_to():
    scene = page(Button("Next", 150, 200), recognised=False)
    said = seen(scene.frame, decode(scene.frame.data), scene.found)
    assert isinstance(said, str) and "no OCR here" in said


def test_the_text_under_the_point_is_found_through_the_rulers_and_the_scale():
    first = page(Button("Next", 150, 200))
    taken = kept(first, "Next")
    assert taken.text == "next"
    left, top, right, bottom = taken.box
    x, y = first.centres["Next"]
    assert left <= x <= right and top <= y <= bottom and right - left < 60  # the text line, in picture px
