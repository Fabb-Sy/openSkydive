"""Run by scripts/check-linux-install.sh with the installed app's own Python: the bridge of the installed .deb opens
a screen stream on a window of this process's own and gets a frame. Usage: check_linux_install.py <bridge dir>.
Needs an X display with Composite (Xvfb's default); no window manager. Changes nothing but its own window."""

import ctypes
import sys
import time
from pathlib import Path

bridge = Path(sys.argv[1])
sys.path.insert(0, str(bridge))  # as the app's `-m` from the bridge directory does
from openskydive_bridge import screen_stream as ss  # noqa: E402

helper = ss.linux_app_helper()
if ss.helper_path() != helper:
    sys.exit(f"the installed bridge would run {ss.helper_path()}, not the package's own helper {helper}")
if ss.offered() is not None:
    sys.exit(f"the installed bridge does not offer the screen stream: {ss.offered()}")
print(f"The installed bridge runs the package's helper: {helper}")

X = ctypes.CDLL("libX11.so.6")
X.XOpenDisplay.restype = ctypes.c_void_p
X.XDefaultRootWindow.restype = ctypes.c_ulong
X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
X.XCreateSimpleWindow.restype = ctypes.c_ulong
X.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 2 + [ctypes.c_uint] * 3 + [
    ctypes.c_ulong] * 2
X.XMapRaised.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
dpy = X.XOpenDisplay(None)
if not dpy:
    sys.exit("no X display (DISPLAY)")
window = X.XCreateSimpleWindow(dpy, X.XDefaultRootWindow(dpy), 120, 80, 320, 200, 0, 0, 0x2A6FDB)
X.XMapRaised(dpy, window)
X.XSync(dpy, 0)
time.sleep(0.5)

with ss.ScreenStream(window_id=window) as stream:
    deadline = time.monotonic() + 10
    frame = stream.latest()
    while frame is None and time.monotonic() < deadline:
        time.sleep(0.05)
        frame = stream.latest()
    if frame is None:
        sys.exit("the installed helper's stream gave no frame in 10 s")
    blue = bytes(frame.pixels[:4])
    print(f"First frame: {frame.width}x{frame.height}, first pixel BGRA {blue.hex()}")
    if (frame.width, frame.height) != (320, 200) or blue[:3] != bytes((0xDB, 0x6F, 0x2A)):
        sys.exit("the frame is not the window's own pixels")
