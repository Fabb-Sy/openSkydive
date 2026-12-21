# Shortcuts design

## Intent

Every action today is a global shortcut on a three-key chord (⌃⌥P on a Mac, Alt+Shift+P on Windows). The
overlay shows none of them. People cannot remember the chords or find them. This change keeps two global
shortcuts, moves the rest into the focused panel with each platform's usual keys, draws each key on its button,
and lets a person rebind any key by pressing it in Settings.

## Goals

1. Two global shortcuts: open the panel or go back to the pill, and Esc Esc to stop.
2. All other shortcuts work while the panel has the keyboard, with ⌘ on a Mac and Ctrl on Windows and Linux.
3. Each button with a shortcut shows its key as a small key cap. Settings has a switch that hides the key caps.
4. Settings → Shortcuts records a new key when you click a row and press the keys.

## Non-goals

1. A Linux build. Linux uses the Windows and Linux defaults when it runs from source.
2. Key caps on the mascot or popover appearances.

## Anti-goals

1. One stray key approving a risky step. Allow needs a modifier (⌘↩ or Ctrl+Enter) and the panel must be focused.
2. Taking keys from other apps. Only the open shortcut and, while a task runs, Esc are global.

## Approaches

1. All 12 shortcuts stay global with a new modifier pair. Rejected: ⌥⇧ plus a letter types symbols on a Mac.
   Each global chord also stops that key working in other apps.
2. Two global shortcuts, the rest in the focused panel. Picked.
3. Option 2 plus a per-action "works everywhere" switch. Rejected for now: no one has asked for it.
   Each switch turned on takes that key from other apps again.

## Default keys

| Action | macOS | Windows and Linux | Works |
| --- | --- | --- | --- |
| Open the panel / back to the pill | ⌥Space | Ctrl+Shift+Space | anywhere |
| Stop | Esc Esc | Esc Esc | anywhere, while a task runs (fixed) |
| Pause / resume | ⌘P | Ctrl+P | in the panel |
| Microphone | ⌘D | Ctrl+D | in the panel |
| Act / Dry run / Guide | ⌘1 / ⌘2 / ⌘3 | Ctrl+1 / 2 / 3 | in the panel |
| Allow / skip a confirmation | ⌘↩ / ⌘⌫ | Ctrl+Enter / Ctrl+Backspace | in the panel |
| Run again | ⌘R | Ctrl+R | in the panel |
| Settings | ⌘, | Ctrl+, | in the panel |

⌘D and Ctrl+D match the microphone key in Google Meet.
The Mac keys avoid ⌘H, ⌘M, ⌘Q and ⌘W. The default macOS app menu that Tauri installs may claim them.

## Decisions

1. The "Pill or panel without taking the keyboard" shortcut (`steps`) is removed. Expand on the pill does the same
   by click. A stored change for `steps` is dropped on load, as unknown actions are today.
2. Windows and Linux share one set of defaults. The code tests for `mac` and treats every other platform alike, so
   the `linux` platform from the open Linux PR (#14) picks up the Windows keys without a change here.
3. Rust keeps the one table of defaults (`src-tauri/src/shortcuts.rs`). Each action is marked global or panel.
   `bind_shortcuts` registers only the global ones.
4. The bar window fetches the bindings with `get_bindings` and fetches them again on `settings-changed`. A
   `keydown` listener on the bar window matches the event against the panel bindings and sends the intent
   through `routeShortcut`, the same function the global shortcuts use.
5. Settings opens from the tray or its shortcut.
6. Settings gains `showKeyHints` (default `true`, serde default for older files). Stored shortcut changes keep their
   format; a stored change for an action that is now a panel key binds that key in the panel.
7. On the pill, which never has the keyboard, only global keys show: ⌥Space on Expand and Esc Esc on Stop.

## Left to the builder

1. Key cap styling in `src/styles/glass.css`, matching `.welcome kbd`.
2. Recorder details: Esc cancels a recording, and a Reset link restores the default.
