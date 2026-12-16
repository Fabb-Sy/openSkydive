"""What the app showed on the elements a step acts on, for the gate to read besides the step's title.

The gate asks before a step whose title names something hard to take back. The title is the model's
words, in whatever language it chose: on the desktop (12-16) a Spanish form task's submit step was
titled "Envía el formulario" and ran unasked. The button it clicked said so in the app's own words.
So the Authorizer keeps, from every tree a run's calls and run_plan's own reads brought back, each
element's words, and hands the gate those of the elements a step's code names (``.element(5)``).

The tree is read as the driver writes it (computer-use 8f79c0b): a line may start with "+" or "~" (what
changed since the last read: "~\t\t105 [x] 切换按钮 (collapsed) Banana, ...", desktop 12-16), with a
heading ("Region: 8 HTML 内容 ...", or "Elements [button]: 5 Enviar | 6 Limpiar", whose role goes with each
element on it), and several elements on one line after " | ".

Erring towards asking: element numbers are the app's, and a run may read several apps; every label a
number had (the latest PER_ELEMENT) counts, so a number some text on screen also shows does not hide a
button's label. The table is built in one pass over a tree and holds at most MAX_ELEMENTS numbers, each
label cut to MAX_LABEL characters: it runs on the event loop, which must stay free to pause or stop.
Nothing here makes a step run that would otherwise be asked about.
"""

import re
from collections import OrderedDict
from typing import Any

_ELEMENT = re.compile(r"\.element\(\s*(\d+)\s*\)")
MAX_TEXT = 2_000_000  # a result larger than this is not read for labels
MAX_LABEL = 200
MAX_ELEMENTS = 5_000
PER_ELEMENT = 4
_MARK = re.compile(r"^[+~]?[ \t]*")
_HEADING = re.compile(r"^[A-Za-z][A-Za-z ]*(?: \[([^\]\n]*)\])?: (?=\d+ )")
_SEGMENT = re.compile(r"^(\d+) (\S.*)$")


def tree_labels(tree: str) -> dict[int, list[str]]:
    """Each element number the tree shows and its words (role first), every time it shows it: one pass."""
    found: dict[int, list[str]] = {}
    for line in tree.splitlines():
        line = _MARK.sub("", line, count=1)
        role = ""
        heading = _HEADING.match(line)
        if heading:
            role, line = heading.group(1) or "", line[heading.end():]
        for part in line.split(" | "):
            match = _SEGMENT.match(part)
            if match is None:
                continue
            words = match.group(2)[:MAX_LABEL]
            if role:
                words = f"{role} {words}"[:MAX_LABEL]
            seen = found.setdefault(int(match.group(1)), [])
            if words not in seen and len(seen) < PER_ELEMENT:
                seen.append(words)
    return found


class ElementLabels:
    def __init__(self):
        self._words: OrderedDict[int, list[str]] = OrderedDict()

    def saw(self, result: Any) -> None:
        """A call's or a read's result: the words of each element in the tree it holds, if any."""
        text = _text(result)
        if "Tree:" not in text or len(text) > MAX_TEXT:
            return
        for number, words in tree_labels(text).items():
            earlier = self._words.pop(number, [])
            self._words[number] = (words + [w for w in earlier if w not in words])[:PER_ELEMENT]
        while len(self._words) > MAX_ELEMENTS:
            self._words.popitem(last=False)  # the numbers not seen for longest

    def of(self, code: str) -> str:
        """Every label the elements this code names had in the trees seen so far, one line each."""
        lines = [w for n in dict.fromkeys(_ELEMENT.findall(code)) for w in self._words.get(int(n), [])]
        return "\n".join(lines)


def _text(result: Any) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        # The raw MCP result (computer_use_agent/toolkit.py): text blocks; an image block's data is not text.
        return "\n".join(_text(value) for key, value in result.items() if key in ("content", "text"))
    if isinstance(result, (list, tuple)):
        return "\n".join(_text(value) for value in result)
    for name in ("content", "text", "data"):
        value = getattr(result, name, None)
        if value is not None:
            return _text(value)
    return ""
