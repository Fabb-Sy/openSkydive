#!/bin/sh
# Builds the harness page and the Swift driver, then runs the checks in an offscreen WKWebView.
# Usage: qa/overlay-webkit/run.sh [OUT_DIR] [--window|--no-window]   (default OUT_DIR: dist/qa-overlay-webkit-run)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
out=${1:-"$repo/dist/qa-overlay-webkit-run"}
mode=${2:---window}
mkdir -p "$out"
(cd "$repo" && QA_OUT="$out/page" npx vite build --config qa/overlay-webkit/vite.config.ts)
swiftc -O "$here/main.swift" -o "$out/overlay-webkit"
exec "$out/overlay-webkit" "$out/page" "$out/shots" "$mode"
