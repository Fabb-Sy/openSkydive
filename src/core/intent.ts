import type { AskPart, Chosen } from "./overlayState";
import type { Mode } from "./protocol";

/** The Settings panes the overlay opens. */
export type Pane = "history" | "models" | "privacy";

/** What a person asked the overlay to do, by click or by key. */
export type Intent =
  | { type: "open" }
  | { type: "close" }
  /** `remote`: the waiting request of another agent this starts, which only it may name. */
  | { type: "submit"; text: string; remote?: string }
  /** Start a task that another agent carries out step by step, through MCP. */
  | { type: "drive"; text: string; remote?: string }
  /** The overlay cannot take up another agent's waiting request now. */
  | { type: "declineRemote"; request: string }
  | { type: "stop" }
  | { type: "pause" }
  | { type: "resume" }
  | { type: "toggleMic" }
  /**
   * The panel's cloud voice switch. No remote request or shortcut makes this intent. `screen` and `screenIdle`: the
   * panel's two picture switches (Qwen only), as they were when the person clicked it.
   */
  | { type: "toggleLiveVoice"; provider?: "qwen" | "gemini"; screen?: boolean; screenIdle?: boolean }
  | { type: "setMode"; mode: Mode }
  | { type: "answer"; allow: boolean }
  /** The panel drew the open question's picture (`shown`), or could not. */
  | { type: "picture"; id: string; shown: boolean }
  /** A part of the open question has been wholly within the panel's visible scroll area. */
  | { type: "seen"; id: string; part: AskPart }
  | { type: "guideNext" }
  /** The settings changed: the view a task goes to, and what the agent may see. */
  | { type: "setPreferences"; chosen: Chosen }
  | { type: "dismiss" }
  /** Opens the Settings window on a pane. */
  | { type: "openPane"; pane: Pane }
  | { type: "retry" };
