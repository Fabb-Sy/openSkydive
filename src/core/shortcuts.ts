export const ACTIONS = [
  "toggle",
  "pause",
  "mic",
  "modeAct",
  "modeDry",
  "modeGuide",
  "allow",
  "skip",
  "rerun",
  "settings",
] as const;

export type Action = (typeof ACTIONS)[number];
export type Platform = "mac" | "windows" | "linux";
export type Bindings = Record<Action, string>;
/** What a button can show a key for: every action, plus the fixed Esc Esc that stops a task. */
export type KeyLabels = Record<Action | "stop", string>;

export interface Clash {
  keys: string;
  actions: Action[];
}

/** Keeps in step with `defaults` in src-tauri/src/shortcuts.rs, which the app reads; this copy serves the browser preview. */
const MAC: Bindings = {
  toggle: "Alt+Space",
  pause: "Cmd+P",
  mic: "Cmd+D",
  modeAct: "Cmd+1",
  modeDry: "Cmd+2",
  modeGuide: "Cmd+3",
  allow: "Cmd+Enter",
  skip: "Cmd+Backspace",
  rerun: "Cmd+R",
  settings: "Cmd+,",
};

/** Windows and Linux: Alt+Space opens the window menu there, and Ctrl plays the part of ⌘. */
const PC: Bindings = {
  toggle: "Ctrl+Shift+Space",
  pause: "Ctrl+P",
  mic: "Ctrl+D",
  modeAct: "Ctrl+1",
  modeDry: "Ctrl+2",
  modeGuide: "Ctrl+3",
  allow: "Ctrl+Enter",
  skip: "Ctrl+Backspace",
  rerun: "Ctrl+R",
  settings: "Ctrl+,",
};

export function defaultBindings(platform: Platform): Bindings {
  return { ...(platform === "mac" ? MAC : PC) };
}

/** Global keys work from any app; the rest work only while the panel has the keyboard. */
export const isGlobal = (action: Action): boolean => action === "toggle";

const normalize = (keys: string): string => {
  const parts = keys.split("+").map((part) => part.trim().toLowerCase());
  const key = parts.pop() ?? "";
  return [...parts.sort(), key].join("+");
};

export const sameKeys = (a: string, b: string): boolean => normalize(a) === normalize(b);

/** Every set of keys that more than one action is bound to, in action order. */
export function findClashes(bindings: Bindings): Clash[] {
  const byKeys = new Map<string, Clash>();
  for (const action of ACTIONS) {
    const id = normalize(bindings[action]);
    const clash = byKeys.get(id) ?? { keys: bindings[action], actions: [] };
    clash.actions.push(action);
    byKeys.set(id, clash);
  }
  return [...byKeys.values()].filter((clash) => clash.actions.length > 1);
}

export type KeyPress = Pick<KeyboardEvent, "code" | "ctrlKey" | "altKey" | "shiftKey" | "metaKey">;

const CODE_NAMES: Record<string, string> = { Comma: ",", Period: ".", Slash: "/", Semicolon: ";", Quote: "'", Minus: "-", Equal: "=" };
const MODIFIER_CODE = /^(Control|Alt|Shift|Meta|OS)(Left|Right)?$/;

/**
 * A key press written as bindings are stored, such as "Cmd+P". Reads the key's place
 * (`code`), because ⌥ changes the character a Mac key types. Null while only modifiers are down.
 */
export function keysOf(press: KeyPress): string | null {
  if (MODIFIER_CODE.test(press.code)) return null;
  const mods = [press.ctrlKey && "Ctrl", press.altKey && "Alt", press.shiftKey && "Shift", press.metaKey && "Cmd"];
  return [...mods.filter((mod) => mod !== false), keyName(press.code)].join("+");
}

/** "KeyP" is "P", "Digit1" is "1", "Comma" is ","; other codes such as "Enter" keep their name. */
const keyName = (code: string): string =>
  /^(?:Key|Digit)(\w)$/.exec(code)?.[1] ?? CODE_NAMES[code] ?? code;

const MAC_SYMBOLS = { Ctrl: "⌃", Control: "⌃", Alt: "⌥", Option: "⌥", Shift: "⇧", Cmd: "⌘", Command: "⌘", Super: "⌘" } as const;
const MAC_MODIFIER = /(Ctrl|Control|Alt|Option|Shift|Cmd|Command|Super)\+/g;
const MAC_LAST_KEY = /(?<=^|\+)(Enter|Backspace)$/;

/** Keys as each system writes them: ⌘↩ on a Mac, Ctrl+Enter elsewhere. An unknown modifier keeps its "+". */
export function keysLabel(keys: string, platform: Platform): string {
  if (platform !== "mac") return keys;
  return keys
    .replace(MAC_LAST_KEY, (key: string) => (key === "Enter" ? "↩" : "⌫"))
    // The pattern matches only the table's names, so the lookup always finds one.
    .replace(MAC_MODIFIER, (_: string, mod: string) => MAC_SYMBOLS[mod as keyof typeof MAC_SYMBOLS]);
}

export function keyLabels(bindings: Bindings, platform: Platform): KeyLabels {
  const labels = { stop: "Esc Esc" } as KeyLabels;
  for (const action of ACTIONS) labels[action] = keysLabel(bindings[action], platform);
  return labels;
}

export const NO_KEY_LABELS: KeyLabels = Object.fromEntries([...ACTIONS, "stop"].map((id) => [id, ""])) as KeyLabels;
