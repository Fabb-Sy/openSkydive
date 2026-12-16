"""Which app is in front, and bringing an app forward.

A click through ``computer`` brings the app it clicks forward and leaves it there, and keys typed
through ``computer`` then go to that app. The Authorizer reads the front app to know where keys
go, brings that app forward before keys or a click at a point when another came in front, and
brings your app back at the edges of the task (see its docstring). Only macOS can read and bring
apps forward here; elsewhere nothing is read or brought back.
"""

import logging
import re
import subprocess
import sys
from typing import Protocol

log = logging.getLogger(__name__)

_PID = re.compile(r'"pid"\s*=\s*(\d+)')
_BUNDLE = re.compile(r'"LSBundlePath"\s*=\s*"([^"]+)"')
_NAME = re.compile(r'"LSDisplayName"\s*=\s*"([^"]+)"')
_BUNDLE_ID = re.compile(r'"CFBundleIdentifier"\s*=\s*"([^"]+)"')
# openSkydive's own bar: clicking it to answer a question brings it to the front, but it is
# never the app keys should go to or the one to bring back (src-tauri/tauri.conf.json).
OWN_BUNDLE_ID = "dev.thinkflowlab.openskydive"
_TIMEOUT = 2.0


class Foreground(Protocol):
    def front(self) -> int | None:
        """The process id of the app in front, or None if that cannot be told."""

    def bring_back(self, app: int) -> bool:
        """Ask for this app to be in front again; whether the request was made."""

    def name(self, app: int) -> str | None:
        """The name the app shows, or None if that cannot be told."""


class MacForeground:
    """Reads the front app from Launch Services and brings one forward the way the Dock does.

    ``open -a`` goes through Launch Services, as clicking the app in the Dock would; an app with
    no window open may open one. ``NSRunningApplication activateWithOptions:`` was tried first:
    from the bridge, a background process, it returned YES and left the other app in front
    (macOS 26). Neither needs a permission: no Accessibility, no Automation and no Apple events.
    """

    def front(self) -> int | None:
        """The app in front; None for openSkydive's own bar, or if it cannot be read."""
        try:
            asn = _lsappinfo("front").strip()
            if not asn:
                return None
            found = _PID.search(_lsappinfo("info", "-only", "pid", asn))
            bundle = _BUNDLE_ID.search(_lsappinfo("info", "-only", "bundleid", asn))
        except (OSError, subprocess.SubprocessError):
            return None
        if bundle is not None and bundle.group(1) == OWN_BUNDLE_ID:
            return None
        return int(found.group(1)) if found else None

    def bring_back(self, app: int) -> bool:
        try:
            asn = _lsappinfo("find", f"pid={app}").strip()
            found = _BUNDLE.search(_lsappinfo("info", "-only", "bundlepath", asn)) if asn else None
            if found is None:
                return False  # it has quit, or has no bundle to open
            opened = subprocess.run(["/usr/bin/open", "-a", found.group(1)], capture_output=True, timeout=_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return False
        return opened.returncode == 0

    def name(self, app: int) -> str | None:
        try:
            asn = _lsappinfo("find", f"pid={app}").strip()
            found = _NAME.search(_lsappinfo("info", "-only", "name", asn)) if asn else None
        except (OSError, subprocess.SubprocessError):
            return None
        return found.group(1) if found else None


def _lsappinfo(*args: str) -> str:
    return subprocess.run(
        ["/usr/bin/lsappinfo", *args], capture_output=True, text=True, timeout=_TIMEOUT, check=False
    ).stdout


def desktop_foreground() -> Foreground | None:
    """The front app of this desktop, or None where it cannot be brought back."""
    if sys.platform != "darwin":
        log.info("Cannot bring your app back to the front here after the agent uses the mouse and keyboard")
        return None
    return MacForeground()
