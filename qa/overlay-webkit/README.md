# Overlay in WebKit: when a picture question offers Allow

Checks, in Apple's WebKit (the engine Tauri uses on macOS), that a picture question's Allow button appears
only once the picture, the question and the screen-text block have each been inside the panel body's visible
area (above the question's buttons, which stay pinned at its bottom), and that collapsing to the pill drops it.

It runs the product's own view, controller, reducer and bridge-line parser (`page/harness.ts` wires them as
`src/main.ts` does in a browser, with a transport the driver feeds). `main.swift` loads the built page in a
`WKWebView` that is never on screen: its `NSWindow` is never ordered front (`--no-window`: no window at all),
and the process runs with activation policy `.prohibited`, so it takes no focus, keyboard or mouse. The page
is served from memory under `qa://app/`; no server runs.

```sh
npm ci                                   # once
qa/overlay-webkit/run.sh                 # builds page + driver into dist/qa-overlay-webkit-run, runs, exit 0 = all pass
qa/overlay-webkit/run.sh /tmp/out --no-window
```

What it does: sets `--body-max` (the panel body's max height, which the app itself sets at start-up) to make
the content fit or overflow, sends `confirm` lines with a 360x220 PNG, 2 or 8 lines of `screen_text` and a
`target`, scrolls the panel body with `scrollTop`, collapses with the `close` intent, expands with the
toggle shortcut's route, and tries Cmd+Enter through the shortcut router. After each step it prints whether
Allow is drawn, the reducer's `picture`/`seen`, the parts' rectangles and frame/scroll/resize counts.

Steps: 1 fits; 2a-2c taller than the panel (top, picture in view with the text under the buttons, end);
2d-2g jump straight to the bottom past the picture, then wheel-sized steps back up; 3a-3d collapse with
Cmd+Enter and a direct allow, expand, scroll through again; 3e-3g collapse and expand when it all fits.

Offscreen WebKit differs from a visible window in one way that matters here: a hidden page
(`document.visibilityState` is `hidden`) runs no `requestAnimationFrame` callbacks at all, while scroll
events and `ResizeObserver` still arrive. The view's own look after the picture is drawn is a frame callback,
so on steps where nothing scrolls afterwards (1b, 3e, 3g) Allow appears offscreen only if a resize delivery
happens to land after the draw. Those steps are printed as INFO, then one scroll event dispatched on the
panel body stands in for the frame (it runs the same check) and that `-after-one-look` step is judged.
`takeSnapshot` of a hidden page returns the page as first painted (background only), so the PNGs in
`shots/` show no panel; the printed rectangles are the evidence of what was in view.

Not covered: the real Tauri window (its chrome, always-on-top, `place_bar` sizing), the real bridge,
real wheel or trackpad input, and a visible window's frame timing.
