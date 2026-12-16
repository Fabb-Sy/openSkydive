#!/usr/bin/env bash
# Installs the bridge and the openJiuwen computer-use agent it drives.
# scripts/start.sh runs it when needed; run it by hand only to use another computer-use checkout.
# Usage: scripts/setup-agent.sh [computer-use checkout dir]
# The default checkout is kept at the commit in scripts/computer-use.ref, the one the installers ship.
# A checkout named here is used as it is.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CU_DIR="${1:-$HOME/.openskydive/computer-use}"
cu_value() { sed -n "s/^$1=//p" "$ROOT/scripts/computer-use.ref"; }
CU_REPO="$(cu_value repo)"
CU_REF="$(cu_value ref)"
POINTER_UNIT="os_adapter/macos/Sources/Control/NativeElementPointerUnit.swift"  # patch-computer-use.sh edits it

command -v uv >/dev/null || { echo "uv is needed: https://docs.astral.sh/uv/"; exit 1; }

# The Linux driver runs on the system Python, which must load AT-SPI through PyGObject.
if [ "$(uname)" = "Linux" ]; then
  DESKTOP_PYTHON="${COMPUTER_USE_PYTHON:-/usr/bin/python3}"
  "$DESKTOP_PYTHON" -c "import gi; gi.require_version('Atspi', '2.0'); from gi.repository import Atspi" 2>/dev/null || {
    echo "The agent needs AT-SPI for $DESKTOP_PYTHON. On Debian or Ubuntu:"
    echo "  sudo apt install \$(cat scripts/linux-packages.txt)"
    exit 1
  }
fi

fetch_ref() {
  git -C "$CU_DIR" fetch -q --depth 1 "$CU_REPO" "$CU_REF"
  git -C "$CU_DIR" checkout -q FETCH_HEAD
}
if [ ! -d "$CU_DIR/.git" ]; then
  mkdir -p "$CU_DIR"
  git init -q "$CU_DIR"
  fetch_ref
elif [ "$(git -C "$CU_DIR" rev-parse HEAD)" != "$CU_REF" ]; then
  if [ $# -gt 0 ]; then
    echo "Note: $CU_DIR is not at computer-use ${CU_REF:0:7}, the commit openSkydive is tested with; using it as it is."
  elif [ -n "$(git -C "$CU_DIR" status --porcelain --untracked-files=no -- . ":(exclude)$POINTER_UNIT")" ]; then
    echo "$CU_DIR has changes of its own, so it is not moved to computer-use ${CU_REF:0:7}." >&2
    echo "Keep them by passing it: scripts/setup-agent.sh $CU_DIR; or remove it to start over." >&2
    exit 1
  else
    echo "Moving $CU_DIR to computer-use ${CU_REF:0:7}, the commit openSkydive is tested with."
    git -C "$CU_DIR" checkout -q -- "$POINTER_UNIT" 2>/dev/null || true  # patched again below
    fetch_ref
  fi
fi

cd "$ROOT/bridge"
[ -d .venv ] || uv venv --python 3.12
uv pip install --python .venv -e ".[dev,mcp]" -e "$CU_DIR[agent]" opentelemetry-exporter-otlp-proto-common

"$ROOT/scripts/patch-computer-use.sh" "$CU_DIR"

# Builds the native helper (Swift on macOS, C# on Windows, AT-SPI on Linux) that sees and uses apps.
(cd "$CU_DIR" && "$ROOT/bridge/.venv/bin/computer-use-build")

echo "The agent is set up. openSkydive asks for permissions and a key when it starts."
