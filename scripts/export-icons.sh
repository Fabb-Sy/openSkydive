#!/usr/bin/env bash
# Renders the brand SVGs to PNGs with transparent backgrounds, then rebuilds the app icon set.
#   scripts/export-icons.sh
# Needs uv and node. macOS draws a tray template from its alpha alone, so an opaque PNG shows as a square.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
uv run -q --with resvg-py==0.5.0 python - <<'PY'
from pathlib import Path

import resvg_py

for source, target, size in [
    ("brand/app-icon.svg", "brand/app-icon.png", 1024),
    ("brand/tray-template.svg", "src-tauri/icons/tray-template.png", 44),
]:
    png = resvg_py.svg_to_bytes(svg_path=source, width=size, height=size)
    Path(target).write_bytes(bytes(png))
    print(f"{source} -> {target} ({size} px)")
PY
npm run -s tauri -- icon brand/app-icon.png -o src-tauri/icons
# The app ships for desktop only; tauri icon also writes mobile sets.
rm -rf src-tauri/icons/android src-tauri/icons/ios
