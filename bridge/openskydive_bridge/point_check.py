"""A cheap check of locate's candidate: what text the picture shows under the point.

The local model points at what looks most like the description even when the target is not
there (on real machines absent targets scored 0.65 to 0.92, as high as present ones), so its
answer is a candidate. This reads the app's window once more, with the driver's text
recognition (``read(view="image", visual="always")``: macOS Vision, Windows OCR), and says
which text line, if any, is under the candidate point. The model then judges whether that is
what it looks for: no Delete button, and the text under the point says "Cancel".

Why text and not the element from the app's tree: the driver (8f79c0b) has no way to ask
which element is at a point. Element positions exist only in each element's native details,
in screen coordinates, after a tree read, and a tree read here would move the tree the
model's own next read is compared with (it would get a diff against a tree it never saw).
A picture read does not touch that. So the check says what text is there, not what kind of
element; with no text under the point (an icon, a picture, empty space), or without text
recognition (Linux, or the driver could not run it), it says the point was not checked.

The text recognised is the app's own content: it is given to the model as quoted data.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .plan_steps import app_handle
from .window_frames import Frame

log = logging.getLogger(__name__)

MARK = "OSD_POINT_CHECK "
MARGIN = 6  # px of the picture around a text line that still count as on it
LABEL = 80  # characters of a recognised line given to the model

Call = Callable[[str, dict], Awaitable[Any]]
Authorize = Callable[..., Awaitable[str | None]]


@dataclass(frozen=True)
class Checked:
    note: str  # for the model, after the candidate
    result: str  # for the run log: text, no_text, unchecked
    text: str | None = None


def check_code(app: str) -> str:
    """One driver call: read the window with text recognition and print the lines' boxes."""
    return (
        f"_osd_o = {app_handle(app)}.read(view=\"image\", visual=\"always\")\n"
        "import json as _osd_json, struct as _osd_struct\n"
        "_osd_s = bytes(_osd_o.screenshot or b'')\n"
        "_osd_v = _osd_o.visual\n"
        f"print({MARK!r} + _osd_json.dumps({{"
        "'source': list(_osd_struct.unpack('>II', _osd_s[16:24])) if _osd_s[:8] == b'\\x89PNG\\r\\n\\x1a\\n' else None, "
        "'elements': None if _osd_v is None else [[e.label, *e.rect] for e in _osd_v.elements], "
        "'detail': '' if _osd_v is None else _osd_v.detail}))"
    )


def parse(result: Any) -> dict | None:
    """The printed line from ``check_code``'s reply, or None."""
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None) if not isinstance(block, dict) else block.get("text")
        for line in (text or "").splitlines():
            if line.startswith(MARK):
                try:
                    found = json.loads(line[len(MARK):])
                except ValueError:
                    return None
                return found if isinstance(found, dict) else None
    return None


def text_at(found: dict, frame: Frame, x: float, y: float) -> Checked:
    """Which recognised line holds (x, y) of ``frame``, from what ``check_code`` printed."""
    source, elements = found.get("source"), found.get("elements")
    if not elements:
        # The driver gives an index only with lines in it; with none (Linux at 8f79c0b: empty, with a detail
        # saying why) it has no text recognition here, which says nothing about what is under the point.
        why = " ".join(str(found.get("detail") or "").split())[:200]
        return Checked("Not checked: the driver gave no text recognition for this picture"
                       + (f" ({why})." if why else "."), "unchecked")
    if not (isinstance(source, list) and len(source) == 2 and all(isinstance(v, int) and v > 0 for v in source)):
        return Checked("Not checked: the size of the driver's capture is unknown.", "unchecked")
    scale_x, scale_y = source[0] / frame.width, source[1] / frame.height
    if abs(scale_x - scale_y) > 0.02 * max(scale_x, scale_y):
        return Checked("Not checked: the window changed size since its picture was read.", "unchecked")
    sx, sy, margin = x * scale_x, y * scale_y, MARGIN * scale_x
    under = []
    for item in elements:
        if not (isinstance(item, list) and len(item) == 5 and isinstance(item[0], str)):
            continue
        label, left, top, width, height = item
        if left - margin <= sx <= left + width + margin and top - margin <= sy <= top + height + margin:
            under.append((width * height, label))
    if not under:
        return Checked("Not checked against a name: the picture shows no text under the point (an icon, a "
                       "picture or empty space); look at the picture before relying on it.", "no_text")
    label = " ".join(min(under)[1].split())[:LABEL]
    return Checked(f"Under the point the picture shows the text {json.dumps(label, ensure_ascii=False)} (text "
                   "recognition, which says nothing of what kind of element it is). Judge from it whether this is "
                   "the target before clicking.", "text", label)


def text_checker(call: Call, authorize: Authorize) -> Callable[[str, Frame, int, int], Awaitable[Checked]]:
    """The check as locate takes it: asked about as any read, then one driver call."""

    async def check(app: str, frame: Frame, x: int, y: int) -> Checked:
        code = check_code(app)
        note = await authorize("Check the point", code)
        if note is not None:
            return Checked("Not checked: reading the window again was not allowed.", "unchecked")
        try:
            result = await call("computer_use", {"title": "Check the point", "code": code})
        except Exception:  # noqa: BLE001 - the candidate is still given, unchecked
            log.warning("locate: could not read the window again to check the point")
            return Checked("Not checked: the window could not be read again.", "unchecked")
        found = None if getattr(result, "isError", False) else parse(result)
        if found is None:
            return Checked("Not checked: the driver did not say what text is in the window.", "unchecked")
        return text_at(found, frame, x, y)

    return check
