#!/usr/bin/env bash
# Runs every test suite: overlay (TypeScript), core (Rust), bridge (Python), build scripts (Python).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.cargo/bin:$HOME/.local/opt/node/bin:$HOME/.local/bin:$PATH"
# generate_context! fails to compile when tauri.conf.json's frontendDist is missing; the tests never load it.
mkdir -p "$ROOT/dist"
cd "$ROOT" && npx tsc --noEmit && npx vitest run
cd "$ROOT/src-tauri" && cargo test --lib --test mcp_mode --test update --test doctor --quiet && cargo clippy --quiet -- -D warnings
cd "$ROOT/bridge" && .venv/bin/python -m pytest -q
cd "$ROOT" && python3 -m unittest discover -s scripts/tests
