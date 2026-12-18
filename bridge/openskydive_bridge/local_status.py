"""Whether the local model's tools are offered on this machine, and why not, for the doctor and Settings.

The same checks ``jiuwen_local_tools.local_tools`` makes when the jiuwen agent starts, in the same order and with
the same reasons, without loading the model or needing openJiuwen. The answer leaves no folder of this machine
in it (``without_paths``): it is shown in the app and printed by ``--doctor``, which people paste into issues.
"""

import re
import sys
from typing import Mapping

from . import screen_text
from .locate_model import Unavailable, choose, cpu_named
from .watch_click import input_watch

# jiuwen_agent.AGENT_VARIABLE and CHOICE: that module needs openJiuwen, which a broken runtime may not import.
AGENT_VARIABLE = "OPENSKYDIVE_AGENT"
AGENT_CHOICE = "jiuwen"
NO_TEXT = "the driver has no text recognition here"
ON_CPU = "on the CPU a picture is about 2 s old before the model answers"
NO_IDLE = "the desktop's idle time cannot be read here"

# A folder in a reason: POSIX (not the // of a URL) or Windows, kept to its last part.
_POSIX = re.compile(r"(?<![\w.:/~])/(?:[^\s/;,()'\"]+/)+([^\s/;,()'\"]*)")
_WINDOWS = re.compile(r"\b[A-Za-z]:\\(?:[^\s\\;,()'\"]+\\)*([^\s\\;,()'\"]*)")


def without_paths(text: str) -> str:
    """``text`` with each absolute path cut to ``…/`` and its last part."""
    return _WINDOWS.sub(lambda found: "…\\" + found.group(1), _POSIX.sub(lambda found: "…/" + found.group(1), text))


def watch_unavailable(env: Mapping[str, str], system: str, recognizes: bool, idle) -> str | None:
    """Why ``watch_and_click`` is not offered where ``locate`` is, or None. ``recognizes``: the window's text can
    be read (the driver's own on macOS and Windows, ``screen_text`` on Linux); ``idle``: the desktop's idle time
    (``hands_off.desktop_idle``)."""
    if system not in ("darwin", "win32") and not recognizes:
        why = screen_text.unavailable(system)
        return NO_TEXT + (f", and {why}" if system.startswith("linux") and why else "")
    if cpu_named(env):
        return ON_CPU
    if not input_watch(idle).readable():
        return NO_IDLE
    return None


def status(env: Mapping[str, str], system: str | None = None, *, backend=None, recognizes: bool | None = None,
           idle=None, stream: str | None | bool = False) -> dict:
    """What the jiuwen agent would offer here: ``locate`` and ``watch_and_click`` (bools), ``reason`` (why the
    first one missing is not offered, or None), ``stream`` (why the area mode would read the window every cycle
    instead of the screen stream, or None) and ``agent`` (whether the jiuwen agent, the one that uses them, is
    the one chosen). The keyword arguments stand in for this machine in tests."""
    system = system or sys.platform
    agent = (env.get(AGENT_VARIABLE) or "").strip().lower() == AGENT_CHOICE
    found = backend if backend is not None else choose(env)
    if isinstance(found, Unavailable):
        return {"agent": agent, "locate": False, "watch_and_click": False, "reason": without_paths(found.reason),
                "stream": None}
    if recognizes is None:
        recognizes = system in ("darwin", "win32") or screen_text.unavailable(system) is None
    if idle is None:
        from .hands_off import desktop_idle

        idle = desktop_idle()
    why = watch_unavailable(env, system, recognizes, idle)
    if stream is False:
        from .screen_stream import offered

        stream = offered(system)
    return {"agent": agent, "locate": True, "watch_and_click": why is None,
            "reason": without_paths(why) if why else None,
            "stream": without_paths(stream) if why is None and stream else None}
