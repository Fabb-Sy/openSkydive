"""Game-board windows as the driver delivers them, for watch_and_click's area mode.

A window of ``SIZE`` px with a grid of grey cells (one or none lit), a score counter outside the
board, and the driver's rulers (64 px right, 38 px below); the text recognition's lines are given
in the pixels of a capture twice as large (a 2x screen), and the caption names the window
(``Window 0: "Board", App: Board``) as the driver's does, so ``window_of`` finds it.

The area the user agrees to (``AREA``) holds the grid and a strip below it, where the negatives
go: things that look like the lit cell but are not it (a "buy a life" button of the same colour,
a block of another size, a block with text on it). Overlays and dialogs are drawn over the
finished picture, as the screen would show them.
"""

from dataclasses import dataclass, field
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from openskydive_bridge.window_frames import RULERS, Frame

SIZE = (480, 360)
SCALE = 2  # capture px per picture px
FONT = ImageFont.load_default(size=14)
CAPTION = ('Image 1.1\nImage: window {w}x{h} px\nWindow 0: "Board", App: Board\n'
           "Window state (independent samples during capture): onScreen=true; ownerForeground=true.\n")

BACKGROUND = (246, 246, 246)
PANEL = (225, 225, 225)
GREY = (190, 190, 190)
LIT = (230, 70, 50)

CELL = 40
GAP = 8
COLUMNS = ROWS = 4
ORIGIN = (150, 42)  # the grid's top-left in the window
AREA = (138, 30, 346, 306)  # [x0, y0, x1, y1]: the grid and the strip below it (y 236 to 300)
STRIP_Y = 240


def cell_box(index: int) -> tuple[int, int, int, int]:
    column, row = index % COLUMNS, index // COLUMNS
    x, y = ORIGIN[0] + column * (CELL + GAP), ORIGIN[1] + row * (CELL + GAP)
    return x, y, x + CELL, y + CELL


def cell_centre(index: int) -> tuple[int, int]:
    x0, y0, x1, y1 = cell_box(index)
    return (x0 + x1) // 2, (y0 + y1) // 2


@dataclass(frozen=True)
class Negative:
    """Something in the area that is not the target. ``aim`` is where a mistaken model points at it."""

    name: str
    box: tuple[int, int, int, int]  # left, top, right, bottom (right and bottom excluded)
    fill: tuple = LIT
    label: str = ""
    ink: tuple = (255, 255, 255)
    ocr: bool = True  # whether text recognition reports its label as a line

    @property
    def aim(self) -> tuple[int, int]:
        if self.label:  # on its fill, off its words
            return self.box[0] + 5, self.box[1] + 5
        return (self.box[0] + self.box[2]) // 2, (self.box[1] + self.box[3]) // 2


def buy_a_life(wide: bool = True) -> Negative:
    """A "buy a life" button of the lit cell's colour, with words on it."""
    if wide:
        return Negative("buy a life", (170, STRIP_Y, 290, STRIP_Y + 32), label="Buy a life")
    return Negative("+1 life", (200, STRIP_Y, 200 + CELL, STRIP_Y + CELL), label="+1")


def other_size(side: int) -> Negative:
    """A plain block of the lit cell's colour and another size."""
    return Negative(f"block {side}", (200, STRIP_Y, 200 + side, STRIP_Y + side))


def with_text(faint: bool) -> Negative:
    """A block of the lit cell's colour and size with text on it: plain to see, or so faint only text recognition sees it."""
    ink = (240, 80, 60) if faint else (20, 20, 20)
    return Negative("labelled", (200, STRIP_Y, 200 + CELL, STRIP_Y + CELL), label="x2", ink=ink)


@dataclass(frozen=True)
class Board:
    """One picture of the game: which cell is lit, the score, the negatives, and what is over it."""

    lit: int | None = None
    score: int = 0
    negatives: tuple[Negative, ...] = ()
    dim: tuple | None = None  # (box, alpha): a translucent dark layer over that part of the window
    dialog: bool = False
    extra_lines: tuple = field(default=())


@dataclass
class Scene:
    frame: Frame
    found: dict
    image: Image.Image


def render(board: Board, *, taken_at: float = 0.0, size=SIZE) -> Scene:
    width, height = size
    image = Image.new("RGB", (width + RULERS[0], height + RULERS[1]), (232, 232, 232))
    image.paste(BACKGROUND, (0, 0, width, height))
    draw = ImageDraw.Draw(image)
    elements: list = []

    def text(label, x, y, ink=(20, 20, 20), recognised=True):
        draw.text((x, y), label, fill=ink, font=FONT, anchor="mm")
        left, top, right, bottom = draw.textbbox((x, y), label, font=FONT, anchor="mm")
        if recognised:
            elements.append([label, left * SCALE, top * SCALE, (right - left) * SCALE, (bottom - top) * SCALE])

    text(f"Score {board.score}", 60, 24)
    text("Lives 3", 60, 48)
    grid_right = ORIGIN[0] + COLUMNS * (CELL + GAP) - GAP
    grid_bottom = ORIGIN[1] + ROWS * (CELL + GAP) - GAP
    draw.rectangle((ORIGIN[0] - 6, ORIGIN[1] - 6, grid_right + 5, grid_bottom + 5), fill=PANEL)
    for index in range(COLUMNS * ROWS):
        x0, y0, x1, y1 = cell_box(index)
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=LIT if index == board.lit else GREY)
    for item in board.negatives:
        x0, y0, x1, y1 = item.box
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=item.fill)
        if item.label:
            text(item.label, (x0 + x1) // 2, (y0 + y1) // 2, ink=item.ink, recognised=item.ocr)
    for line, x, y in board.extra_lines:
        text(line, x, y)
    if board.dim is not None:
        box, alpha = board.dim
        part = image.crop(box)
        image.paste(Image.blend(part, Image.new("RGB", part.size, (0, 0, 0)), alpha), box[:2])
    if board.dialog:
        draw.rectangle((40, 100, 440, 260), fill=(70, 70, 80), outline=(20, 20, 20))
        text("Out of lives", 240, 140, ink=(250, 250, 250))
        text("Continue for 10 coins?", 240, 170, ink=(250, 250, 250))
        draw.rectangle((200, 205, 280, 235), fill=(250, 250, 250))
        text("OK", 240, 220)
    out = BytesIO()
    image.save(out, "PNG")
    frame = Frame(out.getvalue(), image.width, image.height, taken_at, on_screen=True, points_usable=True,
                  caption=CAPTION.format(w=image.width, h=image.height), margins=RULERS)
    found = {"source": [width * SCALE, height * SCALE], "elements": elements, "detail": ""}
    return Scene(frame, found, image)


WHOLE_WINDOW = (0, 0, SIZE[0], SIZE[1])
