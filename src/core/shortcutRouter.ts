import type { Intent } from "./intent";
import { canAllow, isRunning, type OverlayState } from "./overlayState";
import { ACTIONS, isGlobal, sameKeys, type Bindings } from "./shortcuts";

/** How much of the keyboard the overlay claims: more shortcuts are live the more is going on. */
export type Activity = "idle" | "prompt" | "running";

export function activityOf(state: OverlayState): Activity {
  if (state.phase === "idle") return "idle";
  return isRunning(state.phase) ? "running" : "prompt";
}

/** Turns a global shortcut into what it means right now, or `null` when it means nothing. */
export function routeShortcut(action: string, state: OverlayState): Intent | null {
  const running = isRunning(state.phase);
  switch (action) {
    case "toggle":
      return state.phase !== "idle" && state.focused ? { type: "close" } : { type: "open" };
    case "pause":
      if (!running) return null;
      if (state.phase !== "paused") return { type: "pause" };
      return state.resumable ? { type: "resume" } : null;
    case "mic":
      return { type: "toggleMic" };
    case "modeAct":
      return { type: "setMode", mode: "act" };
    case "modeDry":
      return { type: "setMode", mode: "dry" };
    case "modeGuide":
      return { type: "setMode", mode: "guide" };
    case "allow":
      // A question sent with a picture is allowed only once the picture is on screen.
      return canAllow(state) ? { type: "answer", allow: true } : null;
    case "skip":
      return state.phase === "confirm" ? { type: "answer", allow: false } : null;
    case "rerun":
      return state.phase === "failed" || state.phase === "done" ? { type: "retry" } : null;
    case "history":
      return { type: "openPane", pane: "history" };
    case "settings":
      return { type: "openPane", pane: "models" };
    case "stop":
      return running ? { type: "stop" } : null;
    default:
      return null;
  }
}

/** Turns keys pressed in the focused panel into what they mean right now, or `null`. */
export function routeKey(keys: string, bindings: Bindings, state: OverlayState): Intent | null {
  const action = ACTIONS.find((candidate) => !isGlobal(candidate) && sameKeys(bindings[candidate], keys));
  return action === undefined ? null : routeShortcut(action, state);
}
