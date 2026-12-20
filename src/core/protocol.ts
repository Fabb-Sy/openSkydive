/**
 * The one contract between the overlay, the Rust core and the Python bridge.
 * Each message is a single JSON line. `protocol/fixtures.jsonl` holds one
 * example of every message; each language has a contract test against it.
 */

export type Mode = "act" | "dry" | "guide";

export type AgentEvent =
  | { type: "heard"; task: string; text: string; final: boolean }
  | { type: "thinking"; task: string }
  | { type: "step"; task: string; n: number; title: string; dry: boolean }
  | {
      type: "guide";
      task: string;
      n: number;
      total: number;
      title: string;
      shape: string;
      x: number;
      y: number;
      w: number;
      h: number;
      label: string;
    }
  /**
   * `question` is the bridge's own words. `preview` is a picture of what is asked about: present whenever the
   * bridge sent one, and the empty string when what it sent may not be shown (see `isPreviewDataUrl`), so the
   * overlay can refuse to allow it. `screen_text` is text read from the person's window in the area, and
   * `target` the assistant's own words for what it will click; each is left out when it breaks its limits, and
   * `preview` is then the empty string too, so the question cannot be allowed without what it says is shown.
   */
  | {
      type: "confirm";
      task: string;
      id: string;
      question: string;
      allow: string;
      preview?: string;
      screen_text?: string[];
      target?: string;
    }
  | { type: "paused"; task: string; reason: string; resumable: boolean }
  | { type: "resumed"; task: string }
  /** A step is about to press keys (active) or is over. The core handles it; the overlay never sees it. */
  | { type: "keys"; task: string; active: boolean }
  /**
   * An area agreement holds (`busy`, until `until_ms`, Unix ms) or is over (`free`; any state the overlay does not
   * know counts as free). While busy the bar lets the agent's clicks through. The core answers busy with
   * `hands_ready` and hands the overlay its own hands lines; a `free` from the core may carry a `notice` when the
   * bar could not be made clickable again.
   */
  | { type: "hands"; task: string; state: HandsState; agreement: string; until_ms?: number; notice?: string }
  | { type: "undone"; task: string; summary: string }
  | { type: "done"; task: string; summary: string; steps: number }
  | { type: "failed"; task: string; reason: string; detail: string }
  | { type: "stopped"; task: string }
  /**
   * What became of a new instruction sent while the task runs (`follow_up`): `taken` by the agent, which reads it
   * before its next step, and any question then open was withdrawn, answered no; `read` once the agent has it;
   * `not_taken` when this agent cannot change course mid-task, and the task goes on as it was.
   */
  | { type: "steer"; task: string; state: SteerState }
  /**
   * The model this run of the task asks: `brain` when it is the Qwen Omni realtime brain the person chose in Settings,
   * otherwise the configured provider/model. Sent once as each run begins; the panel shows it as a small label.
   */
  | { type: "task_model"; task: string; model: string; brain: boolean }
  /**
   * Cloud voice: whether it is on, connected, what it has cost so far, and why it changed when it was not asked to
   * (Private mode, no key, the cost cap). Not tied to a task.
   */
  | { type: "live_voice"; voice_provider?: "qwen" | "gemini"; on: boolean; connected: boolean; spent_usd: number; reason: string }
  /** What cloud voice heard and did: the intent, the model's words for it and the transcript of the user. */
  | { type: "voice_intent"; intent: string; text: string; heard: string; done: boolean; note: string }
  /**
   * A task the user asked for aloud, in their words: `submit` runs it exactly as if typed; otherwise it waits in the
   * input box for the person to press Run.
   */
  | { type: "voice_request"; text: string; heard: string; submit: boolean }
  /**
   * A change to the running task said aloud, in the user's words: the app sends it on exactly as typed words, a
   * `follow_up` with `steer`, so it waits its turn, withdraws a question and is kept with the task's changes.
   */
  | { type: "voice_audio"; pcm: string }
  | { type: "voice_cut" }
  | { type: "voice_ready" }
  | { type: "voice_listening" }
  | { type: "voice_steer"; task: string; text: string };

export type HandsState = "busy" | "free";
export type SteerState = "taken" | "read" | "not_taken";
const STEER_STATES: readonly SteerState[] = ["taken", "read", "not_taken"];

/** What this overlay can show, sent with every request: it shows a confirm's picture, and allows none without it. */
export type UiFeature = "confirm_picture";
export const OVERLAY_UI: UiFeature[] = ["confirm_picture"];

/** `remote` on a start or drive: the id of the other agent's request it takes up. The core takes it off. */
export type AgentCommand =
  | { type: "start"; task: string; text: string; mode: Mode; ui: UiFeature[]; remote?: string }
  | { type: "drive"; task: string; text: string; mode: Mode; remote?: string }
  | {
      type: "follow_up";
      task: string;
      text: string;
      /** What the task asked and how it ended, for a bridge that has no memory of it. */
      previous_request?: string;
      previous_summary?: string;
      /** Typed while the task ran: a new instruction for that run, which the bridge never starts a run for. */
      steer?: true;
      ui: UiFeature[];
    }
  | { type: "stop"; task: string }
  | { type: "pause"; task: string }
  | { type: "resume"; task: string }
  | { type: "answer"; task: string; id: string; allow: boolean }
  | { type: "set_mode"; mode: Mode }
  | { type: "keys_ready"; task: string }
  /** The core's answer to a `hands` busy: ok once the bar lets clicks through and Esc stops the task. */
  | { type: "hands_ready"; task: string; agreement: string; ok: boolean }
  /** Cloud voice on or off: only the panel's switch sends it. */
  | {
      type: "set_live_voice";
      voice_provider?: "qwen" | "gemini";
      on: boolean;
      /** One small picture of the task's window with each sentence spoken while a task runs. Off when absent. */
      voice_screen?: boolean;
      /** One small picture of the screen with each sentence spoken while no task runs. Off when absent. */
      voice_screen_idle?: boolean;
    };

type FieldKind = "string" | "number" | "boolean";
type EventType = AgentEvent["type"];

const EVENT_FIELDS: Record<EventType, Record<string, FieldKind>> = {
  heard: { task: "string", text: "string", final: "boolean" },
  thinking: { task: "string" },
  step: { task: "string", n: "number", title: "string", dry: "boolean" },
  guide: {
    task: "string",
    n: "number",
    total: "number",
    title: "string",
    shape: "string",
    x: "number",
    y: "number",
    w: "number",
    h: "number",
    label: "string",
  },
  confirm: { task: "string", id: "string", question: "string", allow: "string" },
  paused: { task: "string", reason: "string", resumable: "boolean" },
  resumed: { task: "string" },
  keys: { task: "string", active: "boolean" },
  hands: { task: "string", state: "string", agreement: "string" },
  undone: { task: "string", summary: "string" },
  done: { task: "string", summary: "string", steps: "number" },
  failed: { task: "string", reason: "string", detail: "string" },
  stopped: { task: "string" },
  steer: { task: "string", state: "string" },
  task_model: { task: "string", model: "string", brain: "boolean" },
  live_voice: { on: "boolean", connected: "boolean", spent_usd: "number", reason: "string" },
  voice_intent: { intent: "string", text: "string", heard: "string", done: "boolean", note: "string" },
  voice_request: { text: "string", heard: "string", submit: "boolean" },
  voice_audio: { pcm: "string" },
  voice_cut: {},
  voice_ready: {},
  voice_listening: {},
  voice_steer: { task: "string", text: "string" },
};

export const EVENT_TYPES = Object.keys(EVENT_FIELDS) as EventType[];

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const parseJson = (line: string): unknown => {
  try {
    return JSON.parse(line);
  } catch {
    return null;
  }
};

/** The longest `preview` accepted: 96 KiB of data URL. */
export const PREVIEW_MAX_LENGTH = 98304;

const PREVIEW_DATA_URL = /^data:image\/(?:jpeg|png);base64,[A-Za-z0-9+/=]+$/;

/**
 * True only for a small inline JPEG or PNG: no remote URL, no script, no SVG.
 * Nothing else may ever reach an `<img src>` from a confirm.
 */
export function isPreviewDataUrl(value: unknown): value is string {
  return typeof value === "string" && value.length <= PREVIEW_MAX_LENGTH && PREVIEW_DATA_URL.test(value);
}

/** At most this many lines of screen text, each at most `SCREEN_TEXT_MAX_CHARS` characters. */
export const SCREEN_TEXT_MAX_LINES = 8;
export const SCREEN_TEXT_MAX_CHARS = 80;
export const TARGET_MAX_CHARS = 200;

/** Characters as the bridge counts them: code points, not UTF-16 units. */
const chars = (text: string): number => [...text].length;

/** Screen text the overlay may show: a list of at most 8 strings of at most 80 characters each. */
export function isScreenText(value: unknown): value is string[] {
  return (
    Array.isArray(value) &&
    value.length <= SCREEN_TEXT_MAX_LINES &&
    value.every((line) => typeof line === "string" && chars(line) <= SCREEN_TEXT_MAX_CHARS)
  );
}

/** The assistant's description of its target: a string of at most 200 characters. */
export function isTarget(value: unknown): value is string {
  return typeof value === "string" && chars(value) <= TARGET_MAX_CHARS;
}

/** Reads one line from the bridge. Anything that is not a well-formed event is `null`. */
export function parseEvent(line: string): AgentEvent | null {
  const json = parseJson(line);
  if (!isRecord(json) || json["dir"] !== "event") return null;
  const fields = EVENT_FIELDS[json["type"] as EventType];
  if (fields === undefined) return null;
  const event: Record<string, unknown> = { type: json["type"] };
  for (const [name, kind] of Object.entries(fields)) {
    if (typeof json[name] !== kind) return null;
    event[name] = json[name];
  }
  if (event["type"] === "hands") {
    // An unknown state never leaves the bar unclickable: it is free.
    if (event["state"] !== "busy") event["state"] = "free";
    if (typeof json["until_ms"] === "number") event["until_ms"] = json["until_ms"];
    if (typeof json["notice"] === "string") event["notice"] = json["notice"];
  }
  if (event["type"] === "confirm") {
    // A picture that was sent stays a picture question even when it may not be shown: "" marks it missing.
    if ("preview" in json) event["preview"] = isPreviewDataUrl(json["preview"]) ? json["preview"] : "";
    // Text that was sent but breaks its limits is not "no text": the question says it is shown, so it is a
    // picture question that cannot be shown in full, and cannot be allowed.
    const textBroken = "screen_text" in json && !isScreenText(json["screen_text"]);
    const targetBroken = "target" in json && !isTarget(json["target"]);
    if (textBroken || targetBroken) event["preview"] = "";
    if (isScreenText(json["screen_text"])) event["screen_text"] = [...json["screen_text"]];
    if (isTarget(json["target"])) event["target"] = json["target"];
  }
  if (event["type"] === "steer" && !STEER_STATES.includes(event["state"] as SteerState)) return null;
  return event as AgentEvent;
}


/** Writes one command as a line for the bridge. */
export function serializeCommand(command: AgentCommand): string {
  return JSON.stringify({ dir: "command", ...command });
}
