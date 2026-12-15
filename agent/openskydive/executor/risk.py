"""Key chords in the planner's spelling -> the driver's spelling, and the local risk backstop.

The backstop marks an action risky regardless of the planner's flag, only for cases that are
recognisable from the action alone, without a model or the screen. It covers key chords only:

* cmd+q (quit app), cmd+w (close window/tab), cmd+alt+w (close all windows)
* cmd+Return (send, in mail and chat apps), cmd+BackSpace / cmd+Delete (move to Trash, delete
  line or message), cmd+shift+BackSpace / cmd+alt+shift+BackSpace (empty Trash)
* cmd+shift+q / cmd+alt+shift+q (log out), ctrl+cmd+q (lock screen),
  cmd+alt+Escape (Force Quit dialog)

Not covered, because it is not detectable locally: a plain Return that submits a form or sends a
message, a click on a Send/Delete/Buy button, typed text whose meaning is destructive. Those rely
on the planner's ``risky`` flag.
"""

from __future__ import annotations

from openskydive.actions import Action

_MODIFIERS = {"cmd": "super", "command": "super", "meta": "super", "super": "super", "win": "super",
              "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "opt": "alt", "shift": "shift"}
_KEYS = {"enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab",
         "backspace": "BackSpace", "delete": "Delete", "del": "Delete", "space": "space",
         "left": "Left", "right": "Right", "up": "Up", "down": "Down", "home": "Home", "end": "End",
         "pageup": "Page_Up", "page_up": "Page_Up", "pagedown": "Page_Down", "page_down": "Page_Down",
         **{f"f{i}": f"F{i}" for i in range(1, 13)}}
_ORDER = ("super", "ctrl", "alt", "shift")


def normalize_chord(chord: str) -> str:
    """"Cmd+Shift+T" -> "super+shift+t"; modifiers in a fixed order, the key last."""
    parts = [p.strip() for p in chord.strip().split("+")]
    if chord.strip().endswith("++"):  # "cmd++"
        parts = parts[:-2] + ["+"]
    *mods, key = parts
    if not key:
        raise ValueError(f"empty key in chord {chord!r}")
    try:
        ms = {_MODIFIERS[m.lower()] for m in mods}
    except KeyError as e:
        raise ValueError(f"unknown modifier {e.args[0]!r} in chord {chord!r}") from None
    k = _KEYS.get(key.lower(), key.lower() if len(key) == 1 else key)
    return "+".join([m for m in _ORDER if m in ms] + [k])


_RISKY_CHORDS = {
    "super+q": "quits the app",
    "super+w": "closes the window or tab",
    "super+alt+w": "closes all windows",
    "super+Return": "sends (mail, chat)",
    "super+BackSpace": "deletes (moves to Trash, deletes message or line)",
    "super+Delete": "deletes (moves to Trash, deletes message or line)",
    "super+shift+BackSpace": "empties the Trash",
    "super+alt+shift+BackSpace": "empties the Trash without asking",
    "super+shift+q": "logs out",
    "super+alt+shift+q": "logs out without asking",
    "super+ctrl+q": "locks the screen",
    "super+alt+Escape": "opens Force Quit",
}


def local_risk(action: Action) -> str | None:
    """Why this action is risky by local rule, or None."""
    if action.kind == "key" and action.text:
        try:
            chord = normalize_chord(action.text)
        except ValueError:
            return None
        why = _RISKY_CHORDS.get(chord)
        if why is not None:
            return f"key {chord} {why}"
    return None
