"""The area mode's check of every click: the block under the point is the kind the user agreed to.

Pictures are drawn here as a game board and the things that must not pass for its lit cell.
"""

from PIL import Image, ImageDraw

from openskydive_bridge.color_block import agreed, changed, grow, matches
from openskydive_bridge.region_guard import grid, lines_in, new_text, outside, over

GREY, BLUE, WHITE = (200, 200, 200), (47, 107, 255), (255, 255, 255)
AREA = (100, 100, 500, 500)  # the board: 8 x 8 cells of 50 px, 40 px of colour each


def board(lit=((2, 3),), size=(700, 640), colour=BLUE, cell=40):
    image = Image.new("RGB", size, (245, 245, 245))
    draw = ImageDraw.Draw(image)
    for c in range(8):
        for r in range(8):
            x, y = AREA[0] + c * 50 + 5, AREA[1] + r * 50 + 5
            fill = colour if (c, r) in lit else GREY
            draw.rectangle((x, y, x + (cell if (c, r) in lit else 40) - 1, y + (cell if (c, r) in lit else 40) - 1),
                           fill=fill)
    draw.rectangle((20, 20, 300, 60), fill=(30, 30, 30))  # a title bar with the score
    return image


def middle(c, r):
    return AREA[0] + c * 50 + 25, AREA[1] + r * 50 + 25


def kept():
    block = agreed(board(), *middle(2, 3), AREA, [])
    assert not isinstance(block, str), block
    return block


def test_the_lit_cell_is_agreed_with_its_colour_and_size_and_another_lit_cell_matches():
    block = kept()
    assert block.size == (40, 40) and block.colour == BLUE
    assert "40x40 px of colour #2f6bff" in block.describe()
    moved = board(lit=((6, 1),))
    assert not isinstance(matches(moved, *middle(6, 1), AREA, block, []), str)


def test_a_buy_a_life_button_of_the_same_colour_does_not_pass_for_the_cell():
    image = board(lit=())
    draw = ImageDraw.Draw(image)
    draw.rectangle((305, 255, 344, 294), fill=BLUE)  # the cell's colour and size
    draw.text((308, 268), "+1", fill=WHITE)  # with words on it
    why = matches(image, 325, 275, AREA, kept(), [])
    assert isinstance(why, str) and "not of one even colour" in why


def test_the_same_colour_at_another_size_does_not_pass():
    for cell in (30, 48):
        image = board(lit=((4, 4),), cell=cell)
        why = matches(image, AREA[0] + 4 * 50 + 5 + cell // 2, AREA[1] + 4 * 50 + 5 + cell // 2, AREA, kept(), [])
        assert isinstance(why, str) and "not about 40x40 px" in why, (cell, why)


def test_a_block_with_text_the_recognition_found_does_not_pass_even_when_even():
    image = board(lit=((4, 4),))
    x, y = middle(4, 4)
    lines = [("Bonus", (x - 15, y - 6, x + 15, y + 6))]  # faint text: the colour stays even, the recognition saw it
    why = matches(image, x, y, AREA, kept(), lines)
    assert isinstance(why, str) and "text on the block" in why and "Bonus" in why


def test_a_dimming_overlay_changes_the_colour_and_does_not_pass():
    image = board(lit=((4, 4),))
    dimmed = Image.blend(image, Image.new("RGB", image.size, (0, 0, 0)), 0.3)
    why = matches(dimmed, *middle(4, 4), AREA, kept(), [])
    assert isinstance(why, str) and "is not the agreed one" in why


def test_a_point_on_the_grey_or_on_a_whole_coloured_area_is_not_a_target():
    assert isinstance(matches(board(), *middle(0, 0), AREA, kept(), []), str)  # a grey cell: another colour
    flooded = Image.new("RGB", (700, 640), BLUE)
    assert "larger than a target" in grow(flooded, 300, 300, AREA)
    assert isinstance(agreed(flooded, 300, 300, AREA, []), str)


def test_a_clicked_cell_that_went_grey_has_changed_and_one_lit_again_has_not():
    block = kept()
    assert changed(board(lit=()), block)
    assert not changed(board(), block)


# --- around and over the area ----------------------------------------------------------------------------------


def test_a_score_changing_outside_is_not_a_change_but_a_dialog_is():
    before = board()
    score = board()
    ImageDraw.Draw(score).rectangle((520, 20, 560, 40), fill=(0, 0, 0))  # one block of the score
    content = before.size
    assert outside(grid(before, content), grid(score, content), AREA) is None
    dialog = board()
    ImageDraw.Draw(dialog).rectangle((0, 545, 700, 570), fill=(20, 20, 20))  # a thin bar across the bottom
    assert "wide or tall" in outside(grid(before, content), grid(dialog, content), AREA)
    page = Image.new("RGB", content, (10, 120, 10))
    assert "parts of the window around the area changed" in outside(grid(before, content), grid(page, content), AREA)


def test_a_cell_lighting_is_not_something_over_the_area_but_a_layer_over_it_is():
    before, after = board(), board(lit=((6, 6),))
    content = before.size
    assert over(grid(before, content), grid(after, content), AREA) is None
    covered = board()
    ImageDraw.Draw(covered).rectangle((120, 150, 420, 380), fill=(255, 255, 255))  # a game-over card
    assert "covering" in over(grid(before, content), grid(covered, content), AREA)


def test_new_words_in_the_area_stop_it_and_a_counting_score_does_not():
    area_lines = lines_in([("Score 12", (110, 110, 170, 125)), ("Menu", (600, 20, 640, 35))], AREA)
    assert area_lines == ["Score 12"]
    assert new_text(area_lines, ["Score 13"]) is None
    assert "Game over" in new_text(area_lines, ["Score 13", "Game over"])
