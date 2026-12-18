[← openSkydive](../README.md)

# openSkydive on Linux

openSkydive needs an X11 session. On Wayland the agent can read apps, but it can't take screenshots, click or
type. `start.sh` warns when the session is Wayland. Pick an X11 session, such as "GNOME on Xorg" or
"Plasma (X11)", at the login screen.

You need [uv](https://docs.astral.sh/uv/), [Rust](https://rustup.rs), [Node.js](https://nodejs.org), Git and the
packages in `scripts/linux-packages.txt`. On Debian or Ubuntu:

```bash
git clone https://github.com/ThinkFlowLab/openSkydive && cd openSkydive
sudo apt install $(cat scripts/linux-packages.txt)
scripts/start.sh
```

The window that opens asks only for a model key. Linux has no permissions for it to request. The key goes to
the Secret Service keyring (GNOME Keyring or KWallet). The agent reads apps through AT-SPI, the Linux
accessibility bus. That part runs on the system Python, `/usr/bin/python3`. Set `COMPUTER_USE_PYTHON` to use
another one. The agent's authors test on Debian 13 and report that listing apps can time out on Debian 12.

What differs on Linux:

- The overlay can appear in the agent's screenshots. Tauri can't hide a window from screen capture on Linux.
- Voice works only where WebKitGTK, the Linux webview, has speech recognition. Without it, type the task.
- The menu bar popover opens at the top of the screen, where the pill is. openSkydive can't tell where the tray
  icon is, because Tauri reports no tray icon clicks on Linux. The tray menu works.
- Guide mode places its rings on the whole X screen. With several monitors or display scaling, a ring can land
  off its target.

## The .deb package

The released `.deb` needs a system whose python3 is 3.11 to 3.14, such as Ubuntu 24.04 or 26.04 or Debian 12 or
13. Install it with `sudo apt install ./openSkydive-Linux.deb`. On Ubuntu 22.04, whose python3 is 3.10, apt refuses
it with `Depends: python3 (>= 3.11) but 3.10… is to be installed`: the agent's driver runs on the system python3 and
needs 3.11 or newer, so install openSkydive on Ubuntu 24.04 or newer. What the package depends on, and how to
build it yourself: [Build the installers](building.md#linux-deb).
