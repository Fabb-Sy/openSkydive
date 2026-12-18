"""computer_use code that keeps clicking with nobody checking each click.

A computer_use call runs the model's whole code in the driver; the bridge looks at it once, before it
runs, and asks you at most once. Desktop 12-18: the default agent wrote a loop that read the window,
looked for blue pixels and clicked them, for up to 75 s and 91 clicks. None of those clicks went through
the checks watch_and_click makes before each click (a picture too old, something covering the window, new
text, the title or front app changing, your mouse or keyboard), a pause did not stop it, and the driver's
own timeout never came (it counts time with no command, and the loop sent one all the time).

Two things here, for every path that runs the model's computer_use code:

- ``loop_note``: before it is asked about, code that clicks inside a loop that also reads the screen is not
  run, and the model is told why and what to use instead. Loops of keys, scrolling and reading, or reading
  alone, still run. It reads the code's syntax tree, not its text; code that does not parse is left to the
  driver. It is guidance, not a boundary: a click loop written another way (a function called in a loop,
  no read at all, the loop spread over calls) is not found.
- ``limited``: the boundary. A call that sends input (``gate.is_input``) is cancelled after
  ``INPUT_CALL_LIMIT`` seconds, or as soon as the run is paused, the same way a stop cancels it (the
  driver resets its worker before the next call). A call that only reads is not limited.
"""

import ast
import asyncio
from typing import Any, Awaitable, Callable

from .gate import is_input

# Desktop runs 12-16..12-18 (qa/demo and qa/live results, 891 calls that send input): the longest took 14.0 s
# (scroll to the top, reading as it went), p99 6.4 s. Calls longer than this only read (waits for an export).
INPUT_CALL_LIMIT = 15.0

# Calls that read the screen: the SDK's reads, and the usual ways to grab pixels.
_READS = frozenset({"read", "screenshot", "grab", "capture", "ImageGrab"})
# Calls that click or press something: pointer clicks and drags, and pressing an element.
_CLICKS = frozenset({"click", "double_click", "right_click", "drag", "begin_drag", "drag_point",
                     "perform_action", "invoke"})

WATCH_HINT = "Use the watch_and_click tool to click a target that keeps changing; otherwise act one step at a time."
STEP_HINT = "Act one step at a time instead: one click, then read the result, in separate computer_use calls."


def _called(node: ast.AST) -> set[str]:
    names = set()
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            func = call.func
            if isinstance(func, ast.Attribute):
                names.add(func.attr)
            elif isinstance(func, ast.Name):
                names.add(func.id)
    return names


def _repeated(loop: ast.AST) -> list[ast.AST]:
    """The parts of a loop that run on every turn (a for's iterable, and a comprehension's first, run once)."""
    if isinstance(loop, (ast.For, ast.AsyncFor)):
        return [*loop.body, *loop.orelse]
    if isinstance(loop, ast.While):
        return [loop.test, *loop.body, *loop.orelse]
    first, *rest = loop.generators
    parts = [*first.ifs, *(part for gen in rest for part in (gen.iter, *gen.ifs))]
    if isinstance(loop, ast.DictComp):
        return [*parts, loop.key, loop.value]
    return [*parts, loop.elt]


_LOOPS = (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def watches_and_clicks(code: str) -> bool:
    """Whether the code clicks inside a loop that also reads the screen; strings and comments do not count."""
    try:
        tree = ast.parse(code or "")
    except (SyntaxError, ValueError):
        return False  # the driver answers unreadable code itself
    for loop in ast.walk(tree):
        if isinstance(loop, _LOOPS):
            names = set().union(*(_called(part) for part in _repeated(loop)))
            if names & _READS and names & _CLICKS:
                return True
    return False


def loop_note(code: str, offers_watch: bool) -> str | None:
    """The note for code that clicks in a loop that watches the screen, else None."""
    if not watches_and_clicks(code):
        return None
    return ("Not run: this code clicks inside a loop that reads the screen. Such a loop clicks with none of the "
            "checks the user relies on before each click (a picture too old, something covering the window, new "
            "text, the user moving the mouse), and a pause cannot stop it. "
            + (WATCH_HINT if offers_watch else STEP_HINT))


def limit_note(offers_watch: bool) -> str:
    return (f"Stopped after {INPUT_CALL_LIMIT:g} s: a computer_use call that sends input may not run longer. "
            "Some of its input may have been sent; read the window before acting again. "
            + (WATCH_HINT if offers_watch else STEP_HINT))


PAUSED_NOTE = ("Stopped: the user paused the task while this call was sending input. Some of its input may have "
               "been sent; read the window before acting again, once the task goes on.")


class Cut:
    """A call ``limited`` cancelled, and what the model is told about it."""

    def __init__(self, note: str):
        self.note = note


async def limited(start: Callable[[], Awaitable[Any]], code: str, held: Callable[[], Awaitable[Any]] | None,
                  *, offers_watch: bool = False, limit: float | None = None) -> Any:
    """The call's own result, or a ``Cut`` when it sent input and ran past ``limit`` or ``held()`` came first.

    ``held`` waits for the run's next pause (``Authorizer.held``); None where nothing can pause the run.
    The call is cancelled as a stop cancels it; a cancellation of this call cancels it too.
    """
    if not is_input(code):
        return await start()
    limit = INPUT_CALL_LIMIT if limit is None else limit
    call = asyncio.ensure_future(start())
    hold = asyncio.ensure_future(held()) if held is not None else None
    try:
        done, _ = await asyncio.wait({call} if hold is None else {call, hold}, timeout=limit,
                                     return_when=asyncio.FIRST_COMPLETED)
        if call not in done:
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)
    finally:
        if hold is not None:
            hold.cancel()
        if not call.done():  # this call was cancelled: so is the driver's
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)
    if not call.cancelled():
        return call.result()  # it ended on its own meanwhile, or failed: as it was
    return Cut(PAUSED_NOTE if hold is not None and hold in done else limit_note(offers_watch))
