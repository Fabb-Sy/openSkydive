# Overlay polish: icons, anti-aliased edges, movable bar

Approved from the mock on 2026-12-16 ("Fix all five", grip kept). The border and panel alignment items were
added the same day from review of the live bar.

## Intent

The menu bar icon draws as a white square, the app icon sits on a white square, the bar's rounded ends are
jagged on a 1x display, button icons sit off-centre, and the bar cannot be moved.

## Goals

1. Tray glyph: `src-tauri/icons/tray-template.png` exported from `brand/tray-template.svg` with a transparent
   background, 44x44 px.
2. App icons: `brand/app-icon.png` exported from `brand/app-icon.svg` with a transparent background, then
   `npx tauri icon` run again, both by `scripts/export-icons.sh`. A test reads the bundled images and fails on
   an opaque corner.
3. Button icons: the Expand, Collapse, Dismiss and mic buttons draw inline SVG icons centred in the button.
4. Edges: the bar window is rounded by an anti-aliased layer clip (24 px) on macOS. The private
   `NSVisualEffectView setCornerRadius:` clip is not used.
5. Movable bar: drag by any empty part or the grip; the centre snaps to the screen's centre line within 12 px;
   double-click an empty part to reset; the spot survives a restart.
6. Lines: the glass has one 1 px border of the same weight on every side, and key caps have even borders.
7. Panel alignment: text and marks in every panel row start 10 px inside the padding, and buttons end at the
   padding's right edge.

## Non-goals

The popover style stays anchored to the tray icon and cannot be dragged. The mascot window does not move.

## Approaches for dragging

1. Native drag (`startDragging`): the OS moves the window with no round trip through the page. The app gets
   move events and no end-of-drag event; snapping and saving would need a debounce.
2. Drag driven from the page (chosen): pointer events with pointer capture send the offset from the drag start
   to the core. The core snaps, clamps and moves the window, and saves the spot on release. The rules are pure
   functions in `layout.rs`.

## Design

- The saved spot is the bar's horizontal centre and top edge, in logical pixels. The 640 px pill and the
  680 px panel then stay centred on the same point. No spot means the default place.
- The spot lives in its own file, `bar-spot.json`, beside `settings.json`. A shared file would let a settings
  save overwrite a fresh spot, because the settings window writes the whole settings object.
- Placement picks the monitor whose work area is nearest the spot, then clamps the bar into it.
- Commands: `begin_bar_drag`, `drag_bar { dx, dy }`, `end_bar_drag`, `reset_bar_spot`.

## Left to the builder

Grip styling and the drag threshold (3 px).
