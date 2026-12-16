#!/usr/bin/env bash
# Patches a computer-use checkout so that its macOS helper compiles with Swift 6.3.
# Usage: scripts/patch-computer-use.sh <computer-use checkout dir>
#        scripts/patch-computer-use.sh --filter   (the same edit, from stdin to stdout, on any system)
set -euo pipefail

# computer-use 8f79c0b does not compile with Swift 6.3: a private stored property makes the
# struct's memberwise initializer private. Make it internal until upstream fixes it.
EDIT='s/^    private var hitRequirement: HitRequirement = .ordinary$/    var hitRequirement: HitRequirement = .ordinary/'
if [ "$1" = "--filter" ]; then
  sed "$EDIT"
  exit 0
fi
CU_DIR="$1"
POINTER_UNIT="$CU_DIR/os_adapter/macos/Sources/Control/NativeElementPointerUnit.swift"
# The patch uses BSD sed, and only the macOS helper needs it.
if [ "$(uname)" = "Darwin" ] && [ -f "$POINTER_UNIT" ]; then
  sed -i '' "$EDIT" "$POINTER_UNIT"
fi
