[← openSkydive](../README.md)

# Build the installers

Every installer runs the computer-use commit pinned in `scripts/computer-use.ref`, with the patches in
`scripts/computer-use-patches` applied; a patch that does not apply stops the build. How to add a patch, and what
to do when the pinned commit changes: [scripts/computer-use-patches/README.md](../scripts/computer-use-patches/README.md).

## macOS app and DMG

```bash
scripts/build-dmg.sh
```

This builds `openSkydive.app` and a disk image you drag into Applications. The app includes the agent: a
portable Python 3.12 with computer-use and its helper, built by `scripts/bundle-runtime.sh` (about 4 minutes on an
Apple silicon Mac). On Apple silicon the runtime also has the local model's MLX backend (about 460 MB unpacked,
without the dataset, audio and video packages mlx-vlm asks for and GUI-Actor never loads; the DMG grows from
about 410 MB to about 710 MB); the model's weights are not bundled ([docs/local-model.md](local-model.md)). The app
also includes the screen stream helper, `Contents/Helpers/OpenSkydiveScreenStream.app`, built by
`scripts/build-screen-stream.sh` and signed on its own with the fixed identifier `dev.thinkflowlab.openskydive.capture`
(with `APPLE_SIGNING_IDENTITY`: that identity and the hardened runtime), so the user's Screen Recording permission
for it survives updates. On first use the app copies it to `~/Library/Application Support/openSkydive/` and runs that
copy ([docs/local-model.md](local-model.md#the-screen-stream-macos)). Add `--install` to copy the app into `/Applications` straight away. Without `APPLE_SIGNING_IDENTITY`
the build is ad-hoc signed. The first time, open it, then choose Open Anyway in System Settings → Privacy &
Security.

`--universal` builds one app for Apple silicon and Intel. It has no bundled agent (and no screen stream helper or
MLX backend), because the agent is built for one architecture. Run `scripts/start.sh` in a checkout before opening it.

## Windows setup .exe

```powershell
scripts\build-exe.ps1
```

This builds the agent (`scripts\bundle-runtime.ps1`) and a setup `.exe` in `src-tauri\target\release\bundle\nsis\`
that includes it. Add `-Install` to run it silently for the current user.

## Linux .deb

```bash
scripts/build-linux.sh
```

This builds the agent (`scripts/bundle-runtime.sh`) and a `.deb` package in
`src-tauri/target/release/bundle/deb/` that includes it. Add `--install` to install the `.deb` with apt. The script
then checks the agent inside the package. That check needs a desktop session. On a server, run the script
under `xvfb-run -a`.

The agent's AT-SPI driver runs on the system Python. The build prepares the driver for one Python version: the
system `python3` when it is 3.11 or newer, else the bundled 3.12. The `.deb` depends on that `python3` version
and on `python3-gi`, `gir1.2-atspi-2.0`, `at-spi2-core`, `libx11-6`, `libxi6`, `libxss1` and `libxkbcommon0`. apt
installs them with it. `libxss1` lets the agent see that the mouse or keyboard was used on X11 and pause; without it,
the agent does not pause for the user. `libxi6` tells your keys, wheel and other buttons apart by kind for the area
mode of `watch_and_click`.

To check a built `.deb` as a user gets it, run `scripts/check-linux-install.sh` on a machine where you have sudo and
an X display, and that you do not mind changing: it installs the package with apt, checks the installed app (the
screen stream helper, the runtime, a first frame from the stream, `openskydive --doctor`, the app starting), and
removes it again. It asks for your password twice. It passes when it ends with "Installed, checked and removed".

```bash
DISPLAY=:0 scripts/check-linux-install.sh src-tauri/target/release/bundle/deb/openSkydive_0.1.0_arm64.deb
```

The nightly build runs it on x86_64, on ubuntu-24.04 (the `linux-deb-install` job). No arm64 machine runs it in
CI. On arm64 it passed once by hand, on 2026-12-18: the `.deb` built with `xvfb-run -a scripts/build-linux.sh` from
main `7c8f066` in an Ubuntu 24.04.5 virtual machine (Apple silicon host; about 6 minutes, 198 MiB), and checked
there under `xvfb-run -a -s "-screen 0 1920x1080x24"`. Nothing was left in `/usr` after the removal.

`.github/workflows/build.yml` builds the installers for all three systems on GitHub
every night from `main`, and on demand with `gh workflow run build.yml --ref <branch>`. It attaches them to the
run as artifacts. Pushing a `v*` tag also publishes them as a GitHub Release, named
`openSkydive-macOS.dmg`, `openSkydive-Windows-setup.exe` and `openSkydive-Linux.deb`. The download buttons
in the [README](../README.md#download) link to these names. The released Linux package needs
Python 3.12. The build machine, Ubuntu 22.04, has python3 3.10. The build therefore prepares the driver for the
bundled 3.12.
