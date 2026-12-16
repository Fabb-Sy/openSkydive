# native: macOS screen capture helper

`skydive-capture` runs a ScreenCaptureKit stream on one display (optionally a rectangle of it,
in global screen points) and writes every frame as raw BGRA into a POSIX shared-memory ring of
latest-frame slots. Python reads it through `openskydive.streams.ScreenStream`.

Build (Swift 6, macOS 15+):

    native/build.sh

This produces `native/dist/SkydiveCapture.app` (bundle id `dev.thinkflowlab.openskydive.capture`, ad-hoc
signed with an identifier-only designated requirement so a Screen Recording grant survives
rebuilds). Grant Screen Recording to that app once in System Settings > Privacy & Security >
Screen & System Audio Recording. The helper relaunches itself as its own "responsible process",
so the grant belongs to the app whatever starts it (Terminal, an IDE, Claude).

`skydive-flipwin` is a test-only window that flips colours on command. `tests/streams/test_live_capture.py` uses it.

`skydive-input` (bundled as `native/dist/SkydiveInput.app`, bundle id `dev.thinkflowlab.openskydive.input`, same
signing scheme) is a listen-only event tap for the executor's stop rules; grant it Input Monitoring
once.
