import type { View } from "../core/overlayState";
import type { ModelRef } from "../core/modelRef";
import type { Platform } from "../core/shortcuts";

export type Appearance = "pill" | "popover" | "mascot";

/** The model that decides desktop tasks: the configured `model`, or the Qwen Omni realtime brain in its seat. */
export type TaskModel = "configured" | "qwen-omni";

/** Mirrors `Settings` in src-tauri/src/settings.rs. */
export interface Settings {
  model: ModelRef;
  /** Off ("configured") until picked here; the core refuses it in Private mode and without DashScope variables. */
  taskModel: TaskModel;
  appearance: Appearance;
  /** Where a task goes once it is sent: the steady pill, or the full panel. */
  defaultView: View;
  micOn: boolean;
  confirmRisky: boolean;
  confirmAll: boolean;
  /** Pause before a click or keystroke when you have just used the mouse or keyboard. */
  pauseOnInput: boolean;
  /** The agent sees and acts only in `privateApp`, and nothing is written to History. */
  privateMode: boolean;
  /** The app Private mode shares, as computer-use names it; `null` until one is picked. */
  privateApp: string | null;
  keepHistory: boolean;
  mcpEnabled: boolean;
  shortcuts: Record<string, string>;
  /** Draw each button's shortcut on it in the overlay. */
  showShortcutHints: boolean;
  /** Ask GitHub once a day whether a newer release exists. */
  checkUpdates: boolean;
}

export interface HistoryItem {
  atMs: number;
  request: string;
  mode: string;
  outcome: string;
  summary: string;
  steps: number;
  /** How long the task took. Absent on entries written before durations were kept. */
  durationMs?: number | null;
}

export interface KeyStatus {
  variable: string | null;
  found: boolean;
  /** True when the Demo model is chosen: it needs no key and no permissions. */
  demo?: boolean;
}

/** Whether the Qwen brain can be picked (`brain_status`, src-tauri/src/brain.rs): variable names only, never a value. */
export interface BrainStatus {
  available: boolean;
  missing: string[];
  /** What the brain may spend before it stops, in dollars, until the agent restarts. */
  capUsd: number;
}

/** Whether the fast local model is on, or why not: the `--doctor` check's line (src-tauri/src/doctor.rs). */
export interface LocalModelStatus {
  status: "ok" | "warn" | "missing";
  text: string;
  /** Where to read how to turn it on, or null when it is on. */
  fix: string | null;
}

export interface UpdateStatus {
  current: string;
  /** The newer release the last check found, and the download for this system. */
  available: { version: string; url: string } | null;
}

/** Mirrors `AppNotes` in src-tauri/src/notes.rs. */
export interface AppNotes {
  neverSend: boolean;
  apps: { app: string; notes: string[] }[];
}

/** The notes kept for one app at a time. Each change returns all notes; a refused one rejects with the reason. */
export interface NotesApi {
  appNotes(): Promise<AppNotes>;
  addAppNote(app: string, note: string): Promise<AppNotes>;
  removeAppNote(app: string, index: number): Promise<AppNotes>;
  setNeverSendNotes(on: boolean): Promise<AppNotes>;
}

/** Everything the Settings window needs from the core. */
export interface SettingsApi extends NotesApi {
  load(): Promise<Settings>;
  /** Rejects with a message a person can read. */
  save(settings: Settings): Promise<void>;
  bindings(): Promise<Record<string, string>>;
  platform(): Platform;
  history(): Promise<HistoryItem[]>;
  clearHistory(): Promise<void>;
  keyStatus(): Promise<KeyStatus>;
  brainStatus(): Promise<BrainStatus>;
  /** Keeps the key in the system keychain. It is never written to a file. */
  storeKey(variable: string, key: string): Promise<void>;
  updateStatus(): Promise<UpdateStatus>;
  /** Opens the newer release's download in the browser. */
  openUpdate(): Promise<void>;
  /** The apps that are running now. Rejects with a message a person can read. */
  runningApps(): Promise<string[]>;
  /** Takes several seconds: the check starts the agent's runtime. */
  localModelStatus(): Promise<LocalModelStatus>;
  /** Whether the system has openSkydive's login item switched on. Rejects with a message a person can read. */
  startAtLogin(): Promise<boolean>;
  /** Adds or removes the login item. Rejects with a message a person can read. */
  setStartAtLogin(on: boolean): Promise<void>;
}
