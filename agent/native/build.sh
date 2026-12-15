#!/bin/sh
# Build the capture helper and wrap it in a minimal app bundle with a stable signature.
#
# macOS records a Screen Recording grant against the code's designated requirement. A plain
# `swift build` output is ad-hoc signed and its designated requirement is its own cdhash, so
# every rebuild loses the grant. Here the bundle is ad-hoc signed with a fixed identifier and a
# designated requirement of just that identifier, so a grant survives rebuilds. (Trade-off:
# any local ad-hoc code claiming this identifier would satisfy it. Fine for development; a
# release would sign with a Developer ID instead.)
set -eu
cd "$(dirname "$0")"
ID=dev.thinkflowlab.openskydive.capture
APP=dist/SkydiveCapture.app
swift build -c release
mkdir -p "$APP/Contents/MacOS"
cp .build/release/skydive-capture "$APP/Contents/MacOS/skydive-capture"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$ID</string>
  <key>CFBundleName</key><string>SkydiveCapture</string>
  <key>CFBundleExecutable</key><string>skydive-capture</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>15.0</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST
codesign --force --sign - --identifier "$ID" -r="designated => identifier \"$ID\"" "$APP"
echo "$(pwd)/$APP/Contents/MacOS/skydive-capture"

# Event-tap helper for the executor; Input Monitoring is granted to this bundle, same scheme.
IID=dev.thinkflowlab.openskydive.input
IAPP=dist/SkydiveInput.app
mkdir -p "$IAPP/Contents/MacOS"
cp .build/release/skydive-input "$IAPP/Contents/MacOS/skydive-input"
cat > "$IAPP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$IID</string>
  <key>CFBundleName</key><string>SkydiveInput</string>
  <key>CFBundleExecutable</key><string>skydive-input</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>15.0</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST
codesign --force --sign - --identifier "$IID" -r="designated => identifier \"$IID\"" "$IAPP"
echo "$(pwd)/$IAPP/Contents/MacOS/skydive-input"
