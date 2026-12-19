"""Refuse to inject test input outside xvfb-run + dbus-run-session on Linux."""
import os
import re
import sys
from pathlib import Path


def require_test_display():
    display = os.environ.get("DISPLAY", "")
    auth = os.environ.get("XAUTHORITY")
    if sys.platform != "linux" or not auth or not re.fullmatch(r":\d+", display):
        raise SystemExit("use xvfb-run -a dbus-run-session -- ...")
    parent = os.getppid()
    bus = False
    while parent > 1:
        process = Path(f"/proc/{parent}")
        args = (process / "cmdline").read_bytes().split(b"\0")
        if args[0].split(b"/")[-1] == b"dbus-run-session":
            bus = True
        if any(arg.endswith(b"/xvfb-run") for arg in args[:2]):
            break
        status = (process / "status").read_text()
        parent = int(status.split("PPid:")[1].split()[0])
    else:
        raise SystemExit("no xvfb-run ancestor")
    if not bus or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        raise SystemExit("start dbus-run-session inside xvfb-run")
    # Match the X server owned by our wrapper, including its private authentication file.
    for child in (process / "task" / str(parent) / "children").read_text().split():
        try:
            args = Path(f"/proc/{child}/cmdline").read_bytes().split(b"\0")
        except FileNotFoundError:
            continue
        if (args[0].split(b"/")[-1] == b"Xvfb" and args[1:2] == [display.encode()]
                and b"-auth" in args and args[args.index(b"-auth") + 1] == os.fsencode(auth)):
            break
    else:
        raise SystemExit("DISPLAY does not match the test Xvfb")
    for key in list(os.environ):
        if key in {"AT_SPI_BUS_ADDRESS", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "DBUS_STARTER_ADDRESS"} or key.endswith("_API_KEY"):
            del os.environ[key]
    os.environ.update(GDK_BACKEND="x11", XDG_SESSION_TYPE="x11", QT_QPA_PLATFORM="xcb")
