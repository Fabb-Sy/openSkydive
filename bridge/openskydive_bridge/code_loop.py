"""computer_use code that keeps clicking with nobody checking each click.

A computer_use call runs the model's whole code in the driver; the bridge looks at it once, before it
runs, and asks you at most once. Desktop 12-18: the default agent wrote a loop that read the window,
looked for blue pixels and clicked them, for up to 75 s and 91 clicks. None of those clicks went through
the checks watch_and_click makes before each click (a picture too old, something covering the window, new
text, the title or front app changing, your mouse or keyboard), a pause did not stop it, and the driver's
own timeout never came (it counts time with no command, and the loop sent one all the time).

Two things here, for every path that runs the model's computer_use code:

- ``loop_note`` is guidance. Before a call is asked about, code that clicks or presses keys inside a loop
  that also reads the screen is not run, and the model is told why and what to use instead. Loops of keys
  alone, scrolling and reading, or reading alone, still run. It reads the code's syntax tree, not its text,
  and follows functions the code defines; code that does not parse is left to the driver. Code written to
  get past it (aliases, ``getattr``, ``exec``, a loop spread over calls) is not found: the limit is the
  boundary.
- ``limited`` is the boundary. Every computer_use call is cancelled at its limit, or as soon as the run is
  paused or stopped, whatever its code looks like: ``INPUT_CALL_LIMIT`` for code that may send input
  (``may_send_input``: any input method's name, or any way of reaching one indirectly), ``READ_CALL_LIMIT``
  for the rest. The driver does not hear that a call was cancelled (the MCP client sends no cancellation, and
  ending the activity scope waits for the call), so after cancelling it ``limited`` asks the driver to reset
  (``computer_use_reset``), which kills the worker running the code: its input stops there, not at the next
  call.
"""

import ast
import asyncio
import contextvars
import logging
import re
from typing import Any, Awaitable, Callable

from .gate import is_input

_LOG = logging.getLogger(__name__)

# Desktop runs 12-16..12-18 (qa/demo and qa/live results, 891 calls that send input): the longest took 14.0 s
# (scroll to the top, reading as it went), p99 6.4 s.
INPUT_CALL_LIMIT = 15.0
# The same runs, 777 calls that only read: p99 20 s; 4 took longer than this (63, 63, 65 and 126 s, all waits for
# an export, which can wait in shorter calls). The ceiling for code whose input this module cannot see.
READ_CALL_LIMIT = 60.0
# How long a cut or stopped call waits for the driver to say its worker was reset.
RESET_WAIT = 5.0

# Calls that read the screen: the SDK's reads, an element looked up again (fresh=True), and the usual ways to grab
# pixels. move_and_observe moves the pointer and reads what it shows.
_READS = frozenset({"read", "read_text", "read_details", "move_and_observe", "screenshot", "grab", "capture",
                    "ImageGrab"})
# Calls that act on what was read: pointer clicks and drags, pressing an element, and keys (Enter in place of a
# click). Scrolling is not among them: scrolling and reading is how a list is read.
_ACTS = frozenset({"click", "double_click", "right_click", "drag", "begin_drag", "drag_point", "perform_action",
                   "invoke", "press_key", "type_text", "paste"})
# Every SDK method that sends input (computer-use 8f79c0b, computer_use_engine/client), and the ways to reach one
# without writing its name as a method call.
_INPUT_NAMES = ("click", "double_click", "right_click", "drag", "begin_drag", "drag_point", "release", "move_to",
                "move_and_observe", "scroll", "paste", "type_text", "press_key", "perform_action", "invoke",
                "open_menu", "close", "close_window", "focus", "reopen", "create", "send_input", "input_point")
_INPUT_WORD = re.compile(r"(?<![A-Za-z])(?:" + "|".join(_INPUT_NAMES) + r")(?![A-Za-z])")
_DYNAMIC = frozenset({"getattr", "setattr", "exec", "eval", "compile", "__import__", "import_module", "globals",
                      "locals", "vars", "methodcaller", "attrgetter", "partial", "__getattribute__", "__dict__",
                      "__builtins__", "modules", "importlib", "operator", "functools", "inspect", "ctypes",
                      "subprocess", "os", "Quartz", "AppKit", "pyautogui", "pynput"})

WATCH_HINT = "Use the watch_and_click tool to click a target that keeps changing; otherwise act one step at a time."
STEP_HINT = "Act one step at a time instead: one click, then read the result, in separate computer_use calls."


def _name(func: ast.AST) -> str | None:
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None


def _reads(call: ast.Call) -> bool:
    name = _name(call.func)
    if name in _READS:
        return True
    # app.element(..., fresh=True) reads the tree again.
    return name == "element" and any(k.arg == "fresh" and not (isinstance(k.value, ast.Constant) and not k.value.value)
                                     for k in call.keywords)


def _repeated(loop: ast.AST) -> list[ast.AST]:
    """The parts of a loop that run on every turn (a for's iterable, and a comprehension's first, run once)."""
    if isinstance(loop, (ast.For, ast.AsyncFor)):
        return [*loop.body, *loop.orelse]
    if isinstance(loop, ast.While):
        return [loop.test, *loop.body, *loop.orelse]
    if isinstance(loop, ast.Call):  # map(f, ...) or filter(f, ...): f runs for each item
        return loop.args[:1]
    first, *rest = loop.generators
    parts = [*first.ifs, *(part for gen in rest for part in (gen.iter, *gen.ifs))]
    if isinstance(loop, ast.DictComp):
        return [*parts, loop.key, loop.value]
    return [*parts, loop.elt]


_LOOPS = (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _is_loop(node: ast.AST) -> bool:
    return isinstance(node, _LOOPS) or (isinstance(node, ast.Call) and _name(node.func) in ("map", "filter")
                                        and bool(node.args))


class _Kinds:
    """What a part of the code does, functions it defines and calls (methods too, by name) followed through."""

    def __init__(self, tree: ast.AST):
        self._defined: dict[str, list[ast.AST]] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._defined.setdefault(node.name, []).append(node)

    def of(self, parts: list[ast.AST]) -> tuple[bool, bool]:
        reads = acts = False
        seen: set[int] = set()
        todo = list(parts)
        while todo:
            for node in ast.walk(todo.pop()):
                if not isinstance(node, ast.Call):
                    continue
                name = _name(node.func)
                reads = reads or _reads(node)
                acts = acts or name in _ACTS
                for body in self._defined.get(name or "", ()):
                    if id(body) not in seen:
                        seen.add(id(body))
                        todo.append(body)
        return reads, acts


def watches_and_clicks(code: str) -> bool:
    """Whether the code clicks or presses keys inside a loop that also reads the screen; strings and comments do
    not count."""
    try:
        tree = ast.parse(code or "")
    except (SyntaxError, ValueError):
        return False  # the driver answers unreadable code itself
    kinds = _Kinds(tree)
    return any(all(kinds.of(_repeated(node))) for node in ast.walk(tree) if _is_loop(node))


def loop_note(code: str, offers_watch: bool) -> str | None:
    """The note for code that clicks in a loop that watches the screen, else None."""
    if not watches_and_clicks(code):
        return None
    return ("Not run: this code clicks or presses keys inside a loop that reads the screen. Such a loop acts with "
            "none of the checks the user relies on before each click (a picture too old, something covering the "
            "window, new text, the user moving the mouse). " + (WATCH_HINT if offers_watch else STEP_HINT))


def may_send_input(code: str) -> bool:
    """Whether the code may send input, however it is written: what the gate counts as input, or any input
    method's name anywhere (an attribute, a name, a string), or any way of reaching one indirectly. Errs towards
    yes; only code that plainly just reads gets the longer limit."""
    if is_input(code):
        return True
    try:
        tree = ast.parse(code or "")
    except (SyntaxError, ValueError):
        return True
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            word = node.attr
        elif isinstance(node, ast.Name):
            word = node.id
        elif isinstance(node, ast.alias):
            word = node.name.split(".")[0]
        elif isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            text = node.value.decode("latin-1") if isinstance(node.value, bytes) else node.value
            if _INPUT_WORD.search(text):
                return True
            continue
        else:
            continue
        private = word.startswith("__") or (isinstance(node, ast.Attribute) and word.startswith("_"))
        if word in _INPUT_NAMES or word in _DYNAMIC or private:
            return True
    return False


def limit_note(seconds: float, offers_watch: bool) -> str:
    return (f"Stopped after {seconds:g} s: a computer_use call may not run longer ({INPUT_CALL_LIMIT:g} s for code "
            f"that may send input, {READ_CALL_LIMIT:g} s for code that only reads). The code's worker was reset: "
            "its Python variables are gone, and some of its input may have been sent; read the window before acting "
            "again. To wait longer, wait in several shorter calls. " + (WATCH_HINT if offers_watch else STEP_HINT))


PAUSED_NOTE = ("Stopped: the user paused the task while this call ran. The code's worker was reset: its Python "
               "variables are gone, and some of its input may have been sent; read the window before acting again, "
               "once the task goes on.")
STOPPED_NOTE = "Stopped: the user stopped the task while this call ran."


class Cut:
    """A call ``limited`` cancelled, and what the model is told about it."""

    def __init__(self, note: str):
        self.note = note


async def _reset(reset: Callable[[], Awaitable[Any]] | None) -> None:
    """Ask the driver to kill the worker that ran the cancelled call, and wait a little for it.

    Run in a context of its own: the driver connection drops a call made in an activity turn that has ended (a
    stop ends it), and this reset must reach the driver before that turn's end, which waits for the call."""
    if reset is None:
        return
    resetting = asyncio.get_running_loop().create_task(reset(), context=contextvars.Context())
    try:
        await asyncio.wait_for(asyncio.shield(resetting), RESET_WAIT)
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - the call is over for the bridge either way
        _LOG.warning("Resetting the driver after a cancelled call failed: %s", type(error).__name__)


async def limited(start: Callable[[], Awaitable[Any]], code: str, held: Callable[[], Awaitable[Any]] | None,
                  *, offers_watch: bool = False, reset: Callable[[], Awaitable[Any]] | None = None) -> Any:
    """The call's own result, or a ``Cut`` when it ran past its limit or ``held()`` came first.

    ``held`` waits for the run's next pause or stop (``Authorizer.held``, which says which: "pause" or "stop");
    None where nothing can pause the run. ``reset`` makes the driver kill the worker running the call; it is asked
    for whenever the call is cancelled here, a cancellation of this call (a stop) included.
    """
    limit = INPUT_CALL_LIMIT if may_send_input(code) else READ_CALL_LIMIT
    call = asyncio.ensure_future(start())
    hold = asyncio.ensure_future(held()) if held is not None else None
    try:
        done, _ = await asyncio.wait({call} if hold is None else {call, hold}, timeout=limit,
                                     return_when=asyncio.FIRST_COMPLETED)
        if call not in done:
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)
            if call.cancelled():
                await _reset(reset)
    finally:
        if hold is not None:
            hold.cancel()
        if not call.done():  # this call was cancelled (a stop): so is the driver's
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)
            await _reset(reset)
    if not call.cancelled():
        return call.result()  # it ended on its own meanwhile, or failed: as it was
    if hold is not None and hold in done:
        return Cut(STOPPED_NOTE if hold.result() == "stop" else PAUSED_NOTE)
    return Cut(limit_note(limit, offers_watch))
