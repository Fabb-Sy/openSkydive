import type { Intent } from "./intent";
import { isRunning, type OverlayState } from "./overlayState";
import type { Mode } from "./protocol";

/**
 * A request from another agent, passed on by the core. `request` names one that waits for the overlay: its start
 * brings the id back, or the overlay says it could not take it up.
 */
export type RemoteRequest =
  | { type: "run_task"; text: string; mode: Mode; request?: string }
  | { type: "drive"; text: string; mode: Mode; request?: string }
  | { type: "stop" }
  | { type: "set_mode"; mode: Mode };

/** What a remote request means for the overlay: the same intents a person would make. */
export function routeRemote(request: RemoteRequest, state: OverlayState): Intent[] {
  switch (request.type) {
    case "run_task":
    case "drive": {
      const remote = request.request;
      if (isRunning(state.phase)) return remote === undefined ? [] : [{ type: "declineRemote", request: remote }];
      const start = request.type === "run_task" ? "submit" : "drive";
      return [
        { type: "dismiss" },
        { type: "setMode", mode: request.mode },
        { type: "open" },
        remote === undefined ? { type: start, text: request.text } : { type: start, text: request.text, remote },
      ];
    }
    case "stop":
      return [{ type: "stop" }];
    case "set_mode":
      return [{ type: "setMode", mode: request.mode }];
    default:
      return [];
  }
}
