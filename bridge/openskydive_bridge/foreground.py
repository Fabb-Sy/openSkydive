"""Which app is in front, and bringing it back after a step that took over the mouse and keyboard.

A click through ``computer`` brings the app it clicks forward and leaves it there. When such a
step ends, the app you had in front is brought back. Only macOS can do this here; elsewhere
nothing is brought back.
"""

import ctypes
import logging
import re
import subprocess
import sys
from typing import Protocol

log = logging.getLogger(__name__)

_PID = re.compile(r'"pid"\s*=\s*(\d+)')
_ACTIVATE_ALL_WINDOWS = 1  # NSApplicationActivateAllWindows: as clicking it in the Dock would
_TIMEOUT = 2.0


class Foreground(Protocol):
    def front(self) -> int | None:
        """The process id of the app in front, or None if that cannot be told."""

    def bring_back(self, app: int) -> bool:
        """Ask for this app to be in front again; whether the request was taken."""


class MacForeground:
    """Reads the front app from Launch Services and brings one forward through AppKit.

    Neither needs a permission: no Accessibility, no Automation and no Apple events.
    """

    def __init__(self) -> None:
        objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = (ctypes.c_char_p,)
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = (ctypes.c_char_p,)
        send = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        self._running_app = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32)(send)
        self._activate = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(send)
        self._class = objc.objc_getClass(b"NSRunningApplication")
        self._with_pid = objc.sel_registerName(b"runningApplicationWithProcessIdentifier:")
        self._activate_with = objc.sel_registerName(b"activateWithOptions:")

    def front(self) -> int | None:
        try:
            asn = _lsappinfo("front").strip()
            if not asn:
                return None
            found = _PID.search(_lsappinfo("info", "-only", "pid", asn))
        except (OSError, subprocess.SubprocessError):
            return None
        return int(found.group(1)) if found else None

    def bring_back(self, app: int) -> bool:
        running = self._running_app(self._class, self._with_pid, app)
        if not running:
            return False  # it has quit
        return bool(self._activate(running, self._activate_with, _ACTIVATE_ALL_WINDOWS))


def _lsappinfo(*args: str) -> str:
    return subprocess.run(
        ["/usr/bin/lsappinfo", *args], capture_output=True, text=True, timeout=_TIMEOUT, check=False
    ).stdout


def desktop_foreground() -> Foreground | None:
    """The front app of this desktop, or None where it cannot be read or brought back."""
    if sys.platform != "darwin":
        log.info("Cannot bring your app back to the front here after the agent uses the mouse and keyboard")
        return None
    try:
        return MacForeground()
    except (OSError, AttributeError):
        log.info("Cannot read the front app; your app will not be brought back after the agent clicks")
        return None
