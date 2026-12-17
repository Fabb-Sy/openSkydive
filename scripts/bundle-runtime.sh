#!/usr/bin/env bash
# Builds build/runtime: a portable CPython 3.12 with computer-use (and its native helper: Jiuwen CUA.app on
# macOS, the AT-SPI driver on Linux) and the bridge's dependencies installed into it. build-dmg.sh and
# build-linux.sh put it into the app, so the installed app runs the agent without a checkout.
# Usage: scripts/bundle-runtime.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"

# The computer-use commit openSkydive is tested with, and its repository: scripts/computer-use.ref.
cu_value() { sed -n "s/^$1=//p" "$ROOT/scripts/computer-use.ref"; }
CU_REPO="$(cu_value repo)"
CU_REF="$(cu_value ref)"
BUILD="$ROOT/build"
CU_DIR="$BUILD/computer-use"
RUNTIME="$BUILD/runtime"

command -v uv >/dev/null || { echo "uv is needed: https://docs.astral.sh/uv/" >&2; exit 1; }
command -v cargo >/dev/null || { echo "Rust is needed: https://rustup.rs" >&2; exit 1; }

if [ "$(git -C "$CU_DIR" rev-parse HEAD 2>/dev/null)" != "$CU_REF" ]; then
  rm -rf "$CU_DIR"
  git init -q "$CU_DIR"
  git -C "$CU_DIR" fetch -q --depth 1 "$CU_REPO" "$CU_REF"
  git -C "$CU_DIR" checkout -q FETCH_HEAD
fi
"$ROOT/scripts/patch-computer-use.sh" "$CU_DIR"

echo "Building the computer-use wheel (its Swift helper and Rust reader)."
rm -rf "$BUILD/wheels"
(
  cd "$CU_DIR"
  # The Linux driver is staged with pip, which a venv has only when seeded.
  uv venv -q --clear --seed --python 3.12 .build/venv
  uv pip install -q --python .build/venv --group build -r pyproject.toml
  uv run -q --no-project --python .build/venv python -m build --wheel --no-isolation --outdir "$BUILD/wheels"
)
wheel="$(ls "$BUILD"/wheels/*.whl)"

echo "Installing it into a portable Python."
uv python install -q 3.12
python="$(uv python find --managed-python 3.12)"
python_home="$(cd "$(dirname "$python")/.." && pwd -P)"
rm -rf "$RUNTIME"
cp -Rp "$python_home" "$RUNTIME"
# On Apple silicon Macs the local model's MLX backend comes too (about 790 MB unpacked), so the installed app
# needs only the weights, which the user downloads (docs/local-model.md).
extras=(--extra mcp)
if [ "$(uname)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
  extras+=(--extra local-mlx)
fi
uv pip install -q --python "$RUNTIME/bin/python3" --break-system-packages \
  -r "$ROOT/bridge/pyproject.toml" "${extras[@]}" "$wheel[agent]" opentelemetry-exporter-otlp-proto-common
# Hash-checked bytecode stays valid after copies reset file times, so Python never rewrites it in the app.
"$RUNTIME/bin/python3" -m compileall -q -f -j 0 --invalidation-mode unchecked-hash "$RUNTIME/lib"

PYTHONPATH="$ROOT/bridge" "$RUNTIME/bin/python3" -B -s "$ROOT/scripts/check_runtime.py"
echo "Runtime: $RUNTIME ($(du -sh "$RUNTIME" | cut -f1))"
