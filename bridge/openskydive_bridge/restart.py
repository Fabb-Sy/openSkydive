"""An app that restarted since the driver connection last met it, and reading it again.

The bridge keeps one driver connection for its life. The driver remembers each app by the instance
it met (computer-use 8f79c0b, session/windows.py), so after the app quits and opens again a read of
it says ``target process exited or changed``, and list_windows does not renew it; listing the apps
does (desktop 12-16, QA plan_check restart). In the live QA suite, which reopens Calculator before
each run, two of four warm runs spent two model calls on it: a read that failed, then list_apps.

``Refresher`` wraps a toolkit's ``call`` (both agents' ``computer_use`` goes through it):

- before a task's first ``computer_use`` call it lists the apps once, unseen by the model;
- a call that only reads and fails that way is run once more after listing the apps, and the model
  is told so. A call that acts is never run again: whether its input landed is not known.

Listing the apps is asked of the run's own authorize first, as any call is: Private mode shares one
app only and refuses it, and then nothing is listed and the model meets the error as before.
"""

import ast
import logging
import re
from typing import Any, Awaitable, Callable

_LOG = logging.getLogger(__name__)

RESTARTED = re.compile(r"target process exited or changed|instance selector expired|stale_target")
LIST_APPS = "print(computer.list_apps())"
LIST_TITLE = "List the apps"
REREAD_NOTE = ("(The app had restarted since it was last read: openSkydive listed the apps once and ran this "
               "read again; the result below is the new read.)\n")

# Calls a read-only snippet may make: the driver's looks, and plain functions that only show values.
_LOOKS = frozenset(("app", "list_apps", "list_windows", "read", "document"))
_SHOWS = frozenset(("print", "len", "str", "repr", "list", "sorted"))


def restarted(text: str) -> bool:
    return bool(RESTARTED.search(text or ""))


def reads_only(code: str) -> bool:
    """Whether the code only reads: every call in it is one of the driver's looks or shows a value.

    Anything else (an element, a click, an import, a call through a name it cannot see) is taken as
    possibly acting, and such a call is never run again.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Await, ast.Global, ast.Nonlocal, ast.Delete)):
            return False
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in _SHOWS:
                continue
            if isinstance(func, ast.Attribute) and func.attr in _LOOKS:
                continue
            return False
    return True


def _text(output: Any) -> str:
    data = getattr(output, "data", None)
    content = data.get("content") if isinstance(data, dict) else None
    return f"{getattr(output, 'error', None) or ''}\n{content if isinstance(content, str) else ''}"


class Refresher:
    """Wraps ``call(name, inputs)`` of a toolkit; see the module's note.

    ``connection_call(name, inputs)`` is the driver connection's own call (raw MCP result), used for
    listing the apps so the overlay shows no step for it; ``authorize()`` gives the run's authorize
    now; ``mark(event, **fields)`` writes the run log, if any.
    """

    def __init__(self, call: Callable[[str, dict], Awaitable[Any]], connection_call: Callable[[str, dict], Awaitable[Any]],
                 authorize: Callable[[], Callable[..., Awaitable[str | None]]], mark=lambda event, **fields: None):
        self._call = call
        self._connection_call = connection_call
        self._authorize = authorize
        self._mark = mark
        self._listed = False

    def started(self) -> None:
        """A new task: list the apps again before its first computer_use call."""
        self._listed = False

    async def call(self, name: str, inputs: dict) -> Any:
        if name != "computer_use":
            return await self._call(name, inputs)
        if not self._listed:
            self._listed = True
            await self._list("before_task")
        output = await self._call(name, inputs)
        code = inputs.get("code") if isinstance(inputs, dict) else None
        if getattr(output, "success", True) or not isinstance(code, str) or not restarted(_text(output)):
            return output
        if not reads_only(code):
            self._mark("restarted_not_retried")
            return output
        if not await self._list("after_restart"):
            return output
        again = await self._call(name, inputs)
        data = getattr(again, "data", None)
        if isinstance(data, dict) and isinstance(data.get("content"), str):
            data["content"] = REREAD_NOTE + data["content"]
        self._mark("reread_after_restart", ok=bool(getattr(again, "success", False)))
        return again

    async def _list(self, why: str) -> bool:
        """List the apps once, if the run lets it; whether they were listed."""
        try:
            note = await self._authorize()(LIST_TITLE, LIST_APPS)
            if note is not None:
                self._mark("apps_not_listed", why=why)  # Private mode, or the run is held
                return False
            result = await self._connection_call("computer_use", {"title": LIST_TITLE, "code": LIST_APPS})
            ok = not getattr(result, "isError", False)
        except Exception as error:  # noqa: BLE001 - a failed listing leaves the call as it was
            _LOG.info("Listing the apps failed: %s", type(error).__name__)
            ok = False
        self._mark("apps_listed", why=why, ok=ok)
        return ok
