"""What the app showed on the elements a step acts on, for the gate to read besides the step's title.

The gate asks before a step whose title names something hard to take back. The title is the model's
words, in whatever language it chose: on the desktop (12-16) a Spanish form task's submit step was
titled "Envía el formulario" and ran unasked. The button it clicked said so in the app's own words.
So the Authorizer keeps, from every tree a run's calls brought back, each element's words, and hands
the gate those of the elements a step's code names (``.element(5)``).

Erring towards asking: element numbers are the app's, and a run may read several apps; a number seen
in any of them counts, and the latest tree's words for it win. Nothing here makes a step run that
would otherwise be asked about.
"""

import re
from typing import Any

_ELEMENT = re.compile(r"\.element\(\s*(\d+)\s*\)")
MAX_TEXT = 2_000_000  # a result larger than this is not read for labels


class ElementLabels:
    def __init__(self):
        self._words: dict[int, str] = {}

    def saw(self, result: Any) -> None:
        """A call's result: the words of each element in the tree it holds, if any."""
        from .plan_steps import element_label, tree_elements

        text = _text(result)
        if "Tree:" not in text or len(text) > MAX_TEXT:
            return
        for number in tree_elements(text):
            words = element_label(text, number)
            if words:
                self._words[number] = words

    def of(self, code: str) -> str:
        """The words of the elements this code names, as the trees seen so far show them, one line each."""
        return "\n".join(self._words.get(int(n), "") for n in dict.fromkeys(_ELEMENT.findall(code))).strip()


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
