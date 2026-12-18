#!/usr/bin/env bash
# Builds openSkydive for Linux: a .deb package that includes the agent's runtime
# (scripts/bundle-runtime.sh), so the app runs without a checkout.
# Usage: scripts/build-linux.sh [--install]
#   --install  also installs the .deb with apt (asks for your password)
# Needs uv, Rust, Node.js, a desktop session for the final check, and the packages in scripts/linux-packages.txt.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.cargo/bin:$HOME/.local/opt/node/bin:$HOME/.local/bin:$PATH"
cd "$ROOT"

need() {
  echo "Building openSkydive needs $1. $2" >&2
  exit 1
}
[ "$(uname)" = "Linux" ] || need "Linux" "Use scripts/build-dmg.sh on a Mac and scripts\\build-exe.ps1 on Windows."
command -v cargo >/dev/null || need "Rust" "Install it from https://rustup.rs"
command -v npm >/dev/null || need "Node.js" "Install it from https://nodejs.org"
pkg-config --exists webkit2gtk-4.1 dbus-1 2>/dev/null ||
  need "the Linux build packages" "On Debian or Ubuntu: sudo apt install \$(cat scripts/linux-packages.txt)"

install=0
for arg in "$@"; do
  case "$arg" in
    --install) install=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

[ -d node_modules ] || npm ci
"$ROOT/scripts/bundle-runtime.sh"
# The screen stream helper (watch_and_click's fast area mode). The package puts it beside the bridge, where the
# bridge looks for it (screen_stream.linux_app_helper).
"$ROOT/scripts/build-screen-stream.sh"

# The agent's AT-SPI driver is staged for the desktop Python that computer-use picks, so the .deb asks for that version.
desktop_python="$(build/runtime/bin/python3 -B -s -E -c '
import subprocess
from computer_use.paths import linux_python
version = "import sys; print(*sys.version_info[:2], sep=\".\")"
print(subprocess.run([linux_python(), "-I", "-S", "-c", version], check=True, capture_output=True, text=True).stdout)')"
major="${desktop_python%.*}"
minor="${desktop_python#*.}"
depends="\"python3 (>= $major.$minor)\", \"python3 (<< $major.$((minor + 1)))\""
# curl makes the update check and xdg-utils opens its download link. The screen stream helper links libX11, libXext,
# libXcomposite and libXdamage.
for package in python3-gi gir1.2-atspi-2.0 at-spi2-core libx11-6 libxext6 libxcomposite1 libxdamage1 libxi6 libxss1 \
  libxkbcommon0 curl xdg-utils; do
  depends="$depends, \"$package\""
done
python3 scripts/third_party_licenses.py --out build/THIRD_PARTY_LICENSES.txt --standard-texts scripts/license-texts \
  --overrides scripts/license-overrides.json --adapted scripts/adapted-code.json --cargo-manifest src-tauri/Cargo.toml --node-root . \
  --rust-target "$(rustc -vV | sed -n 's/^host: //p')" \
  --python-site build/runtime/lib/python3.12/site-packages --python-site-label bridge/runtime/lib/python3.12/site-packages
npx tauri build --bundles deb --config src-tauri/tauri.runtime.conf.json \
  --config src-tauri/tauri.licenses.conf.json --config src-tauri/tauri.screen-stream-linux.conf.json \
  --config "{\"bundle\": {\"linux\": {\"deb\": {\"depends\": [$depends]}}}}"

out="src-tauri/target/release/bundle"
deb="$(ls -t "$out"/deb/*.deb | head -n 1)"

# Checks the copy of the runtime inside the package, which is what an installed app runs.
unpacked="$(mktemp -d)"
trap 'rm -rf "$unpacked"' EXIT
dpkg-deb -x "$deb" "$unpacked/deb"
for bridge in "$unpacked"/deb/usr/lib/*/bridge; do
  PYTHONPATH="$bridge" OPENSKYDIVE_CHECK_SCREEN_STREAM=1 \
    "$bridge/runtime/bin/python3" -B -s "$ROOT/scripts/check_runtime.py" ||
    { echo "The packaged copy of the agent runtime in $bridge is incomplete." >&2; exit 1; }
done
echo
echo "Package:  $ROOT/$deb"

if [ "$install" = 1 ]; then
  sudo apt install -y "$ROOT/$deb"
  echo "Installed. Start openSkydive from your app menu."
fi
