"""Synthetic app windows as the driver delivers them, for watch_and_click's tests.

A window of ``SIZE`` px is drawn, then the driver's rulers (64 px right, 38 px below) are added, as
every delivered window picture has them; the text recognition's lines are given as the driver gives
them, in the pixels of a capture twice as large (a 2x screen), so every test also maps through the
rulers and the scale as ``point_check`` does. The caption names the window (``Window 0: "Wizard"``) as
the driver's does, so the loop knows which window it reads and clicks.
"""

from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from openskydive_bridge.window_frames import RULERS, Frame

SIZE = (400, 300)
SCALE = 2  # capture px per picture px
FONT = ImageFont.load_default(size=14)


@dataclass(frozen=True)
class Button:
    label: str
    x: int
    y: int
    w: int = 90
    h: int = 28
    fill: tuple = (255, 255, 255)
    ink: tuple = (30, 30, 30)


@dataclass(frozen=True)
class Text:
    label: str
    x: int
    y: int


@dataclass(frozen=True)
class Icon:
    """A flat square with no text: a toolbar icon, a game's lit cell, a row's delete mark."""

    name: str
    x: int
    y: int
    colour: tuple = (220, 60, 60)
    side: int = 22


@dataclass
class Scene:
    frame: Frame
    found: dict
    image: Image.Image
    centres: dict


CAPTION = 'Image 1.1\nImage: window {w}x{h} px\nWindow {n}: "{title}", App: Wizard\n'


def window(items, *, size=SIZE, taken_at=0.0, recognised=True, title="Wizard", number=0) -> Scene:
    width, height = size
    image = Image.new("RGB", (width + RULERS[0], height + RULERS[1]), (232, 232, 232))
    image.paste((246, 246, 246), (0, 0, width, height))
    draw = ImageDraw.Draw(image)
    elements, centres = [], {}

    def text(label, x, y, ink=(20, 20, 20)):
        draw.text((x, y), label, fill=ink, font=FONT, anchor="mm")
        left, top, right, bottom = draw.textbbox((x, y), label, font=FONT, anchor="mm")
        elements.append([label, left * SCALE, top * SCALE, (right - left) * SCALE, (bottom - top) * SCALE])

    for item in items:
        if isinstance(item, Button):
            draw.rounded_rectangle((item.x, item.y, item.x + item.w, item.y + item.h), 6, fill=item.fill,
                                   outline=(200, 200, 200))
            centre = (item.x + item.w // 2, item.y + item.h // 2)
            text(item.label, *centre, ink=item.ink)
            centres[item.label] = centre
        elif isinstance(item, Text):
            text(item.label, item.x, item.y)
            centres[item.label] = (item.x, item.y)
        else:
            draw.rectangle((item.x, item.y, item.x + item.side, item.y + item.side), fill=item.colour)
            centres[item.name] = (item.x + item.side // 2, item.y + item.side // 2)
    out = BytesIO()
    image.save(out, "PNG")
    frame = Frame(out.getvalue(), image.width, image.height, taken_at, on_screen=True, points_usable=True,
                  margins=RULERS, caption=CAPTION.format(w=image.width, h=image.height, n=number, title=title))
    found = {"source": [width * SCALE, height * SCALE], "elements": elements if recognised else [],
             "detail": "" if recognised else "no OCR here"}
    return Scene(frame, found, image, centres)


def page(*items, body=("Choose what to install.", "It takes about a minute."), **options) -> Scene:
    """A dialog: two body lines at the top, the given items below."""
    return window([Text(line, 200, 30 + 22 * i) for i, line in enumerate(body)] + list(items), **options)
