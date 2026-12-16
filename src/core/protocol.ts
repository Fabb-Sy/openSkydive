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
  /** `preview`, when present and valid (see `isPreviewDataUrl`), is a small picture of what is asked about. */
  | { type: "confirm"; task: string; id: string; question: string; allow: string; preview?: string }
  | { type: "paused"; task: string; reason: string; resumable: boolean }
  | { type: "resumed"; task: string }
  /** A step is about to press keys (active) or is over. The core handles it; the overlay never sees it. */
  | { type: "keys"; task: string; active: boolean }
  | { type: "undone"; task: string; summary: string }
  | { type: "done"; task: string; summary: string; steps: number }
  | { type: "failed"; task: string; reason: string; detail: string }
  | { type: "stopped"; task: string };

export type AgentCommand =
  | { type: "start"; task: string; text: string; mode: Mode }
  | { type: "drive"; task: string; text: string; mode: Mode }
  | {
      type: "follow_up";
      task: string;
      text: string;
      /** What the task asked and how it ended, for a bridge that has no memory of it. */
      previous_request?: string;
      previous_summary?: string;
    }
  | { type: "stop"; task: string }
  | { type: "pause"; task: string }
  | { type: "resume"; task: string }
  | { type: "answer"; task: string; id: string; allow: boolean }
  | { type: "set_mode"; mode: Mode }
  | { type: "keys_ready"; task: string };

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
  undone: { task: "string", summary: "string" },
  done: { task: "string", summary: "string", steps: "number" },
  failed: { task: "string", reason: "string", detail: "string" },
  stopped: { task: "string" },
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
  // An optional picture: kept only when it is one the overlay may show, otherwise left out.
  if (event["type"] === "confirm" && isPreviewDataUrl(json["preview"])) event["preview"] = json["preview"];
  return event as AgentEvent;
}

/** Writes one command as a line for the bridge. */
export function serializeCommand(command: AgentCommand): string {
  return JSON.stringify({ dir: "command", ...command });
}
