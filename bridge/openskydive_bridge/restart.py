"""An app that restarted (or quit) since the driver connection last met it.

The bridge keeps one driver connection for its life. The driver remembers each app by the instance
it met (computer-use 8f79c0b, session/windows.py), so after the app quits and opens again a read of
it says ``target process exited or changed``, and list_windows does not renew it; listing the apps
does (desktop 12-16, QA plan_check restart). In the live QA suite, which reopens Calculator before
each run, two of four warm runs spent two model calls on it: a read that failed, then list_apps.

``Refresher`` does two things, for both agents:

- before a task's first ``computer_use`` call (a rail placed before the authorize rail, so nothing
  runs between a call's yes and its dispatch) it lists the apps once, unseen by the model;
- after a ``computer_use`` call that fails that way it lists the apps once and tells the model. It
  never runs the call again: a read by name of an app that is not running opens it (the driver's
  ``allow_launch`` is on by default, interaction/read/app_read/pipeline.py), so after a task quit the
  app a read again would start it, and a call that acts may or may not have landed.

Listing is a look the bridge makes on its own. It is asked of the run's ``Authorizer.may_look``, which
waits while the run is paused and refuses what Private mode does not share (computer.list_apps reaches
past the one shared app), and which changes none of the step accounting ``Authorizer.__call__`` keeps.
"""

import asyncio
import logging
import re
import time
from typing import Any, Awaitable, Callable

_LOG = logging.getLogger(__name__)

# The driver's errors for an app it met through an instance that is gone (8f79c0b).
RESTARTED = re.compile(r"target process exited or changed|instance selector expired")
LIST_APPS = "print(computer.list_apps())"
LIST_TITLE = "List the apps"
LIST_TIMEOUT = 5.0  # a listing is about 0.2 s on the desktop; it never holds a call up longer than this
RESTART_NOTE = ("\n(The app quit or restarted since it was last read. openSkydive listed the apps once, so a new "
                "read finds it if it is running; nothing was read or done again. A read by name opens an app "
                "that is not running: if the task quit it, do not read it again.)")
NOT_LISTED_NOTE = ("\n(The app quit or restarted since it was last read, and listing the apps is not allowed "
                   "here: it cannot be read again in this task.)")


# What both agents are told up front (preamble.py puts it before every request): the same words on each path.
PROMPT = ("If reading an app says `target process exited or changed`, the app quit or restarted: openSkydive "
          "then lists the apps once for you, and a new read finds it if it is running. A read by name opens an "
          "app that is not running: if the task quit it, do not read it again.")


def restarted(text: str) -> bool:
    return bool(RESTARTED.search(text or ""))


def _text(output: Any) -> str:
    data = getattr(output, "data", None)
    content = data.get("content") if isinstance(data, dict) else None
    return f"{getattr(output, 'error', None) or ''}\n{content if isinstance(content, str) else ''}"


class Refresher:
    """See the module's note.

    ``call(name, inputs)`` is the toolkit's own call; ``connection_call(name, inputs)`` the driver
    connection's (raw MCP result), used for listing so the overlay shows no step for it;
    ``authorize()`` gives the run's authorize now (an ``Authorizer``, or a stand-in with no
    ``may_look``, which lists nothing); ``mark(event, **fields)`` writes the run log, if any.
    """

    def __init__(self, call: Callable[[str, dict], Awaitable[Any]], connection_call: Callable[[str, dict], Awaitable[Any]],
                 authorize: Callable[[], Any], mark=lambda event, **fields: None, clock=time.monotonic):
        self._call = call
        self._connection_call = connection_call
        self._authorize = authorize
        self._mark = mark
        self._clock = clock
        self._listed = False

    def started(self) -> None:
        """A new task: list the apps again before its first computer_use call."""
        self._listed = False

    async def before_call(self) -> None:
        """Before a computer_use call is asked about: the task's first lists the apps."""
        if not self._listed:
            self._listed = True
            await self.list("before_task")

    async def call(self, name: str, inputs: dict) -> Any:
        output = await self._call(name, inputs)
        if name != "computer_use" or getattr(output, "success", True) or not restarted(_text(output)):
            return output
        note = RESTART_NOTE if await self.list("after_restart") else NOT_LISTED_NOTE
        data = getattr(output, "data", None)
        if isinstance(data, dict) and isinstance(data.get("content"), str):
            data["content"] += note
        return output

    async def list(self, why: str) -> bool:
        """List the apps once, if the run lets it; whether they were listed."""
        started = self._clock()
        may_look = getattr(self._authorize(), "may_look", None)
        try:
            note = "no run" if may_look is None else await may_look(LIST_APPS)
            if note is not None:
                self._mark("apps_not_listed", why=why)  # Private mode, or no run
                return False
            listing = asyncio.ensure_future(
                self._connection_call("computer_use", {"title": LIST_TITLE, "code": LIST_APPS}))
            listing.add_done_callback(_quietly)
            # Not cancelled when it is slow: the driver resets its session after a cancelled call (computer-use
            # 8f79c0b, computer_use_agent/connection.py _invoke), which drops the model's variables and
            # numbers the apps anew. It is left to finish; the connection's lock holds the next call until then.
            result = await asyncio.wait_for(asyncio.shield(listing), LIST_TIMEOUT)
            ok = not getattr(result, "isError", False)
        except TimeoutError:
            self._mark("apps_listed", why=why, ok=False, timed_out=True,
                       ms=round((self._clock() - started) * 1000, 1))
            return False
        except Exception as error:  # noqa: BLE001 - a failed listing leaves the call as it was
            _LOG.info("Listing the apps failed: %s", type(error).__name__)
            ok = False
        self._mark("apps_listed", why=why, ok=ok, ms=round((self._clock() - started) * 1000, 1))
        return ok


def _quietly(listing: "asyncio.Future") -> None:
    """A listing left to finish after its timeout: its outcome is not used, and its error is not logged."""
    if not listing.cancelled():
        listing.exception()
