import { isPreviewDataUrl, isScreenText, isTarget, type AgentEvent, type Mode, type SteerState, type VoiceProvider } from "./protocol";
import type { Settings } from "../settings/api";

export type Phase =
  | "idle"
  | "prompt"
  | "thinking"
  | "working"
  | "guiding"
  | "paused"
  | "confirm"
  | "undone"
  | "done"
  | "failed";

export interface StepRecord {
  n: number;
  title: string;
  dry: boolean;
}

/**
 * A new instruction typed while the task runs: `sending` until the bridge answers, then as the bridge said (see the
 * `steer` event), or `ended` when the task ended first and the words are given back. `after` is how many steps had
 * come when the agent read it, so it shows in its place among them; `null` until then.
 */
export interface Steering {
  text: string;
  state: "sending" | SteerState | "ended";
  after: number | null;
}

export interface GuideMark {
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

/** The pill is one steady line; the panel shows the whole task and takes a follow-up. */
export type View = "pill" | "panel";

/** An earlier request in the same conversation, and how it ended. */
export interface Turn {
  request: string;
  summary: string;
}

/** What the agent may see: every app, the one app Private mode shares, or nothing until one is picked. */
export type Sharing = { kind: "all" } | { kind: "app"; app: string } | { kind: "unpicked" };

/** What the overlay starts with: the stored settings, or its own defaults in the browser preview, which has none. */
export function preferencesIn(settings: Pick<Settings, "micOn" | "defaultView" | "privateMode" | "privateApp"> | null): Preferences {
  return settings === null ? {} : { micOn: settings.micOn, ...chosenIn(settings) };
}

/** The overlay's part of the settings, which can change while it is open. */
export type Chosen = Pick<OverlayState, "defaultView" | "sharing">;

export function chosenIn(settings: Pick<Settings, "defaultView" | "privateMode" | "privateApp">): Chosen {
  const { defaultView, privateMode, privateApp } = settings;
  if (!privateMode) return { defaultView, sharing: { kind: "all" } };
  return { defaultView, sharing: privateApp === null || privateApp === "" ? { kind: "unpicked" } : { kind: "app", app: privateApp } };
}

export const PICK_APP = "Pick the app to share";

/**
 * Where a question's picture is: `none` for a question sent without one; `pending` until the panel has drawn it;
 * `shown` once it has; `missing` when it was sent but may not, or could not, be shown.
 * A question sent with a picture can be allowed only once it is `shown`, and only while the panel shows it:
 * once the panel lets go of it (collapsed, paused) it is `pending` again, to be drawn and seen anew.
 */
export type Picture = "none" | "pending" | "shown" | "missing";

/**
 * The parts of a picture question the person must have had in the panel's visible scroll area before Allow
 * appears: the picture, the question (which holds its limits: how many clicks, for how long), and the text read
 * from the window when there is any.
 */
export type AskPart = "picture" | "question" | "screenText";

/** The largest picture, in pixels each way, the overlay draws; a larger one is `missing`. */
export const PICTURE_MAX_SIDE = 1024;

export interface ConfirmRequest {
  id: string;
  /** The bridge's own words. */
  question: string;
  allow: string;
  /** A picture of what is asked about, shown under the question. Never stored anywhere else. */
  preview: string | null;
  picture: Picture;
  /** Text read from the person's window in the area, one line each. */
  screenText: string[];
  /** What the assistant says it will click, in its own words. */
  target: string | null;
  /** The parts of a picture question that have been within the panel's visible scroll area while it was open. */
  seen: AskPart[];
  /** The view the person had before this question opened the panel, to go back to once it is answered. */
  returnTo: View | null;
}

/** What of a picture question must be seen before it may be allowed. */
export function partsToSee(confirm: ConfirmRequest): AskPart[] {
  return confirm.screenText.length > 0 ? ["picture", "question", "screenText"] : ["picture", "question"];
}

/**
 * True when the open question may be allowed now: it needs no picture, or the panel is on screen with its picture
 * drawn and the picture, the question and the window's text have each been within its visible scroll area.
 */
export function canAllow(state: OverlayState): boolean {
  const confirm = state.phase === "confirm" ? state.confirm : null;
  if (confirm === null) return false;
  if (confirm.picture === "none") return true;
  return (
    confirm.picture === "shown" && state.view === "panel" && partsToSee(confirm).every((part) => confirm.seen.includes(part))
  );
}

/** True when the open question came with a picture: it is answered in the panel, never in the pill. */
export const asksWithPicture = (state: OverlayState): boolean =>
  state.confirm !== null && state.confirm.picture !== "none";

export interface OverlayState {
  phase: Phase;
  mode: Mode;
  micOn: boolean;
  /** The task whose events are accepted. `null` means none is live. */
  task: string | null;
  /** What the person asked for. */
  request: string;
  /** True when the request continues the previous task's conversation. */
  followUp: boolean;
  /** The last new instruction typed while this task runs, and those the agent took, in order. */
  steering: Steering | null;
  instructions: Steering[];
  /** What is in the input: typed, or heard so far. */
  draft: string;
  step: StepRecord | null;
  steps: StepRecord[];
  /** The pointer shown now; `guides` holds the whole sequence. */
  guide: GuideMark | null;
  guides: GuideMark[];
  guideIndex: number;
  confirm: ConfirmRequest | null;
  /** The one line the pill shows for paused, undone, done and failed. */
  message: string;
  detail: string;
  startedAt: number | null;
  elapsedMs: number;
  /** Which of the two views is on screen while a task is shown. */
  view: View;
  /** The view a task goes to once it is sent, chosen in settings. */
  defaultView: View;
  /** True while the bar holds the keyboard: the prompt, or a panel opened by the person. */
  focused: boolean;
  /** Earlier requests in this conversation, oldest first. */
  turns: Turn[];
  /** False while the agent itself waits for the desktop to go idle: only it can end that pause. */
  resumable: boolean;
  /** Where to return to when a pause ends. */
  resumeTo: Phase;
  /** What the agent may see, chosen in settings. */
  sharing: Sharing;
  /** The one app the current task shares, kept as it was when the task was sent. */
  shared: string | null;
  /**
   * The area agreement in force, while the bar lets the agent's clicks through: only the pill shows, and it can
   * be neither clicked nor opened. `null` when none holds.
   */
  hands: string | null;
  /** Shown on the pill when the core could not make the bar clickable again after an agreement. */
  handsNotice: string;
  /** Cloud voice as the bridge last said it is; off until the bridge says on. */
  liveVoice: LiveVoice;
}

export interface LiveVoice {
  provider?: VoiceProvider;
  /** The switch was clicked. The bridge has yet to confirm or refuse the request. */
  opening?: VoiceProvider;
  listening: boolean;
  on: boolean;
  connected: boolean;
  spentUsd: number;
  /** Why it is off when it was not turned off, or the last thing it heard and did. */
  note: string;
}

export const LIVE_VOICE_OFF: LiveVoice = { listening: false, on: false, connected: false, spentUsd: 0, note: "" };

export type UiAction =
  | { type: "ui/open" }
  | { type: "ui/close" }
  | { type: "ui/submit"; task: string; text: string; at: number }
  /** A new instruction for the task that runs, typed while it works. */
  | { type: "ui/steer"; text: string }
  | { type: "ui/stop" }
  | { type: "ui/dismiss"; newPrompt?: boolean }
  | { type: "ui/toggleMic" }
  | { type: "ui/openingVoice"; provider: VoiceProvider | null }
  /** Text put in the input box for the person to run: a spoken task that cloud voice did not run by itself. */
  | { type: "ui/draft"; text: string }
  | { type: "ui/setMode"; mode: Mode }
  | { type: "ui/answer"; allow: boolean }
  /** The panel drew the question's picture, or could not. */
  | { type: "ui/pictureShown"; id: string }
  | { type: "ui/pictureFailed"; id: string }
  /** A part of the question has been wholly within the panel's visible scroll area. */
  | { type: "ui/partSeen"; id: string; part: AskPart }
  | { type: "ui/guideNext" }
  | { type: "ui/setPreferences"; chosen: Chosen }
  | { type: "ui/tick"; at: number };

export type OverlayInput = AgentEvent | UiAction;

const RUNNING: readonly Phase[] = ["thinking", "working", "guiding", "paused", "confirm", "undone"];

export const isRunning = (phase: Phase): boolean => RUNNING.includes(phase);

export type Preferences = Partial<Pick<OverlayState, "micOn" | "mode" | "defaultView" | "sharing">>;

export function initialState(preferences: Preferences = {}): OverlayState {
  const defaultView = preferences.defaultView ?? "pill";
  return {
    phase: "idle",
    mode: "act",
    micOn: true,
    task: null,
    request: "",
    followUp: false,
    steering: null,
    instructions: [],
    draft: "",
    step: null,
    steps: [],
    guide: null,
    guides: [],
    guideIndex: 0,
    confirm: null,
    message: "",
    detail: "",
    startedAt: null,
    elapsedMs: 0,
    resumeTo: "thinking",
    resumable: true,
    sharing: { kind: "all" },
    shared: null,
    hands: null,
    handsNotice: "",
    liveVoice: LIVE_VOICE_OFF,
    ...preferences,
    view: defaultView,
    defaultView,
    focused: false,
    turns: [],
  };
}

/** Keeps the settings a person chose; forgets everything about the task. */
const toIdle = (state: OverlayState): OverlayState => ({
  ...initialState({ mode: state.mode, micOn: state.micOn, defaultView: state.defaultView, sharing: state.sharing }),
  liveVoice: { ...state.liveVoice, listening: false },
});

/** Where a request can be typed: the prompt, or under the answer of a finished task. */
const TAKES_REQUEST: readonly Phase[] = ["prompt", "done", "failed"];

function submit(state: OverlayState, action: Extract<UiAction, { type: "ui/submit" }>): OverlayState {
  const text = action.text.trim();
  if (!TAKES_REQUEST.includes(state.phase) || text === "") return state;
  const { sharing } = state;
  if (sharing.kind === "unpicked") {
    const detail = "Private mode is on. Choose the app in Settings → Privacy and safety.";
    return { ...toIdle(state), phase: "failed", request: text, message: PICK_APP, detail };
  }
  const followUp = state.task !== null;
  const turns = followUp ? [...state.turns, { request: adoptedRequest(state), summary: state.message }] : [];
  return {
    ...toIdle(state),
    // The microphone session survives a typed task and follow-ups. Its first frame is reported only once.
    liveVoice: state.liveVoice,
    phase: "thinking",
    task: state.task ?? action.task,
    request: text,
    followUp,
    turns,
    startedAt: action.at,
    shared: sharing.kind === "app" ? sharing.app : null,
  };
}

/** A guide the agent has finished explaining, its pointers still on screen while the person goes through them. */
const guideFinished = (state: OverlayState): boolean => state.phase === "guiding" && state.message !== "";

/**
 * Whether a new instruction can be typed now: the agent still works on the task and the bar is not letting clicks
 * through. Not for a guide the agent has finished: nothing would read it.
 */
export const takesSteering = (state: OverlayState): boolean =>
  isRunning(state.phase) && state.hands === null && !guideFinished(state);

/**
 * What the task was asked, with the changes the agent read while it ran: what a retry runs, what a follow-up
 * recalls and what the history keeps. A change it never read is not in it (it was given back).
 */
export function adoptedRequest(state: OverlayState): string {
  const read = state.instructions.filter((given) => given.state === "read").map((given) => given.text);
  return [state.request, ...read.map((text) => `Changed while it ran: ${text}`)].join("\n\n");
}

function steer(state: OverlayState, typed: string): OverlayState {
  const text = typed.trim();
  // One at a time: the next waits until the bridge has answered for this one.
  if (!takesSteering(state) || text === "" || state.steering?.state === "sending") return state;
  return { ...state, steering: { text, state: "sending", after: null } };
}

/**
 * The bridge's answer to a new instruction. Once taken, a question that was open is gone: the bridge answered it no
 * for the agent to plan again, so its Allow can no longer be pressed. A pause stays as it was.
 */
function steered(state: OverlayState, said: SteerState): OverlayState {
  const { steering } = state;
  if (said === "read") {
    // The agent reads every instruction it has taken at once, before its next step.
    if (!state.instructions.some((given) => given.after === null)) return state;
    const after = state.steps.length;
    const instructions = state.instructions.map((given) => (given.after === null ? { ...given, state: said, after } : given));
    const last = steering?.state === "taken" ? { ...steering, state: said, after } : steering;
    return { ...state, steering: last, instructions };
  }
  if (steering === null || steering.state !== "sending") return state;
  const answered = { ...steering, state: said };
  if (said === "not_taken") return { ...state, steering: answered };
  const next = { ...state, steering: answered, instructions: [...state.instructions, answered] };
  if (state.phase === "confirm") return { ...next, phase: "thinking" };
  // The pointers were for the old instruction: they go, and the agent's new ones take their place.
  if (state.phase === "guiding") return { ...next, phase: "thinking", guide: null, guides: [], guideIndex: 0 };
  if (state.phase === "paused" && state.resumeTo === "confirm") return { ...next, resumeTo: "thinking" };
  if (state.phase === "paused" && state.resumeTo === "guiding") {
    return { ...next, resumeTo: "thinking", guide: null, guides: [], guideIndex: 0 };
  }
  return next;
}

/**
 * The task ended before new words reached the agent: before the bridge answered for them, or taken but never read.
 * They are given back, to send as a follow-up, and are not among the changes the task was run with.
 */
function unsent(state: OverlayState): OverlayState {
  if (isRunning(state.phase)) return state;
  const unread = state.instructions.filter((given) => given.after === null);
  const sending = state.steering?.state === "sending" ? [state.steering] : [];
  const back = [...unread, ...sending].map((given) => given.text);
  if (back.length === 0) return state;
  const instructions = state.instructions.filter((given) => given.after !== null);
  return { ...state, instructions, steering: { text: back.join(" "), state: "ended", after: null } };
}

/** True once no more pointers can come: the known total is shown, or the agent has finished. */
export function guideComplete(state: OverlayState): boolean {
  const total = state.guide?.total ?? 0;
  if (total > 0) return state.guides.length >= total;
  return state.message !== "";
}

function nextGuide(state: OverlayState): OverlayState {
  if (state.phase !== "guiding") return state;
  const guideIndex = state.guideIndex + 1;
  const guide = state.guides[guideIndex];
  if (guide !== undefined) return { ...state, guideIndex, guide };
  if (!guideComplete(state)) return state;
  return { ...state, phase: "done", guide: null, guides: [], guideIndex: 0, message: state.message || "Guide finished" };
}

function addGuide(state: OverlayState, mark: GuideMark): OverlayState {
  const guides = [...state.guides, mark];
  return { ...state, phase: "guiding", guides, guide: guides[state.guideIndex] ?? mark };
}

function finish(state: OverlayState, summary: string): OverlayState {
  if (state.phase === "guiding") return { ...state, message: summary };
  return { ...state, phase: "done", message: summary, detail: "", guide: null, confirm: null };
}

function reduceUi(state: OverlayState, action: UiAction): OverlayState {
  switch (action.type) {
    case "ui/open":
      // While the bar lets clicks through, nothing the person could not click may open over the area.
      if (state.hands !== null) return state;
      if (state.phase === "idle") return { ...state, phase: "prompt", draft: "", view: "panel", focused: true };
      return { ...state, view: "panel", focused: true };
    case "ui/close":
      if (state.phase === "prompt") return toIdle(state);
      if (state.phase === "idle" || (state.view === "pill" && !state.focused)) return state;
      return { ...keepChosenView(state), view: "pill", focused: false };
    case "ui/setPreferences":
      // Cloud voice stays as the bridge says it is: the controller asks it off for Private mode, and the line and badge
      // go off when the bridge says it is off, never before.
      return { ...state, ...action.chosen, liveVoice: action.chosen.sharing.kind === "all" ? state.liveVoice :
        { ...state.liveVoice, listening: false, note: "" } };
    case "ui/draft":
      // The prompt, or a finished task's box, where words run as its follow-up.
      return ["prompt", "done", "failed"].includes(state.phase) ? { ...state, draft: action.text } : state;
    case "ui/submit":
      return submit(state, action);
    case "ui/steer":
      return steer(state, action.text);
    case "ui/stop":
      return toIdle(state);
    case "ui/dismiss":
      return action.newPrompt ? reduceUi(toIdle(state), { type: "ui/open" }) : toIdle(state);
    case "ui/toggleMic":
      return { ...state, micOn: !state.micOn };
    case "ui/openingVoice":
      return { ...state, liveVoice: action.provider ? { ...LIVE_VOICE_OFF, opening: action.provider } : LIVE_VOICE_OFF };
    case "ui/setMode":
      return isRunning(state.phase) ? state : { ...state, mode: action.mode };
    case "ui/answer":
      if (state.phase !== "confirm" || (action.allow && !canAllow(state))) return state;
      return { ...state, phase: "thinking", confirm: null, view: state.confirm?.returnTo ?? state.view };
    case "ui/pictureShown":
    case "ui/pictureFailed":
      return pictureDrawn(state, action.id, action.type === "ui/pictureShown" ? "shown" : "missing");
    case "ui/partSeen":
      return partSeen(state, action.id, action.part);
    case "ui/guideNext":
      return nextGuide(state);
    case "ui/tick":
      return isRunning(state.phase) && state.startedAt !== null
        ? { ...state, elapsedMs: Math.max(0, action.at - state.startedAt) }
        : state;
  }
}

/** The person collapsed the panel a question opened: from then on the view is theirs, kept once it is answered. */
const keepChosenView = (state: OverlayState): OverlayState =>
  state.confirm?.returnTo == null ? state : { ...state, confirm: { ...state.confirm, returnTo: null } };

/** True while the panel is on screen with the open question in it, so its picture can be in the page. */
const panelShowsQuestion = (state: OverlayState): boolean => state.phase === "confirm" && state.view === "panel";

/** Once missing, a picture stays missing: only a new question can bring the allow button back. */
function pictureDrawn(state: OverlayState, id: string, picture: "shown" | "missing"): OverlayState {
  const { confirm } = state;
  if (confirm === null || confirm.id !== id || confirm.picture === "none" || confirm.picture === "missing") return state;
  if (!panelShowsQuestion(state) || confirm.picture === picture) return state;
  return { ...state, confirm: { ...confirm, picture } };
}

/** A part counts as seen only for the open question, while the panel shows it with its picture drawn. */
function partSeen(state: OverlayState, id: string, part: AskPart): OverlayState {
  const { confirm } = state;
  if (confirm === null || confirm.id !== id || confirm.picture !== "shown" || !panelShowsQuestion(state)) return state;
  if (confirm.seen.includes(part)) return state;
  return { ...state, confirm: { ...confirm, seen: [...confirm.seen, part] } };
}

/**
 * A picture the panel no longer shows (collapsed to the pill, or the question paused) is let go of by the view:
 * it goes back to `pending` and nothing of it counts as seen until it is drawn and seen again.
 */
function letGoOfPicture(state: OverlayState): OverlayState {
  const { confirm } = state;
  if (confirm === null || panelShowsQuestion(state)) return state;
  if (confirm.picture !== "shown" && confirm.seen.length === 0) return state;
  return { ...state, confirm: { ...confirm, picture: confirm.picture === "shown" ? "pending" : confirm.picture, seen: [] } };
}

function confirmOf(event: Extract<AgentEvent, { type: "confirm" }>, view: View): ConfirmRequest {
  // Text sent but past its limits makes the question one whose parts cannot all be shown: never "no text".
  const broken =
    (event.screen_text !== undefined && !isScreenText(event.screen_text)) || (event.target !== undefined && !isTarget(event.target));
  const sent = event.preview !== undefined || broken;
  const preview = sent && !broken && isPreviewDataUrl(event.preview) ? event.preview : null;
  const picture = !sent ? "none" : preview === null ? "missing" : "pending";
  return {
    id: event.id,
    question: event.question,
    allow: event.allow,
    preview,
    picture,
    screenText: isScreenText(event.screen_text) ? [...event.screen_text] : [],
    target: isTarget(event.target) ? event.target : null,
    seen: [],
    returnTo: picture !== "none" && view !== "panel" ? view : null,
  };
}

function reduceHeard(state: OverlayState, event: Extract<AgentEvent, { type: "heard" }>): OverlayState {
  return state.phase === "prompt" && state.micOn ? { ...state, draft: event.text } : state;
}

function reduceTaskEvent(
  state: OverlayState,
  event: Exclude<AgentEvent, { type: "heard" | "live_voice" | "voice_intent" | "voice_request" | "voice_steer" | "voice_cut" | "voice_ready" | "voice_listening" | "voice_audio" }>,
): OverlayState {
  if (event.task !== state.task || !isRunning(state.phase)) return state;
  switch (event.type) {
    // Once a guide is on screen it stays there while the agent goes on looking and thinking.
    case "thinking":
      return state.phase === "guiding" ? state : { ...state, phase: "thinking" };
    case "step": {
      const step = { n: event.n, title: event.title, dry: event.dry };
      const phase = state.phase === "guiding" ? "guiding" : "working";
      return { ...state, phase, step, steps: [...state.steps, step] };
    }
    case "guide": {
      const { type: _type, task: _task, ...mark } = event;
      return addGuide(state, mark);
    }
    case "confirm": {
      const asked = confirmOf(event, state.view);
      // A question that follows one that opened the panel goes back to the same view.
      const confirm = asked.picture === "none" ? asked : { ...asked, returnTo: asked.returnTo ?? state.confirm?.returnTo ?? null };
      // A question with a picture is answered in the panel, where the picture, its text and the whole question show.
      return { ...state, phase: "confirm", confirm, view: confirm.picture === "none" ? state.view : "panel" };
    }
    case "paused":
      return {
        ...state,
        phase: "paused",
        message: event.reason,
        resumable: event.resumable,
        resumeTo: state.phase === "paused" ? state.resumeTo : state.phase,
      };
    case "resumed":
      return state.phase === "paused" ? { ...state, phase: state.resumeTo, message: "" } : state;
    case "keys":
    case "hands":
      return state;
    case "steer":
      return steered(state, event.state);
    case "undone":
      return { ...state, phase: "undone", message: event.summary };
    case "done":
      return unsent(finish(state, event.summary));
    case "failed":
      return unsent({ ...state, phase: "failed", message: event.reason, detail: event.detail, guide: null, confirm: null });
    case "stopped":
      return toIdle(state);
  }
}

const isUiAction = (input: OverlayInput): input is UiAction => input.type.startsWith("ui/");

/** Text on the pill while the bar lets the agent's clicks through. */
export const HANDS_BUSY = "Clicking in the area: press Esc to stop (moving the mouse also stops it)";

/** Events of the task that end the agreement; the core puts the bar back before they come, and so does this. */
const ENDS_HANDS: readonly AgentEvent["type"][] = ["confirm", "failed", "done", "stopped", "paused"];

/** True while the open question is shown, or paused on. */
export const asking = (state: OverlayState): boolean =>
  state.phase === "confirm" || (state.phase === "paused" && state.resumeTo === "confirm");

function reduceHands(state: OverlayState, event: Extract<AgentEvent, { type: "hands" }>): OverlayState {
  const noticed = event.notice === undefined ? state : { ...state, handsNotice: event.notice };
  if (event.state === "free") return noticed.hands === event.agreement ? { ...noticed, hands: null } : noticed;
  // Never over a question: its buttons could not be clicked.
  if (event.task !== state.task || !isRunning(state.phase) || asking(state)) return noticed;
  return { ...keepChosenView(noticed), hands: event.agreement, view: "pill", focused: false };
}

/** The whole behaviour of the overlay: what it shows after each thing that happens. */
export function reduce(state: OverlayState, input: OverlayInput): OverlayState {
  if (isUiAction(input)) return letGoOfPicture(reduceUi(state, input));
  if (input.type === "live_voice") return reduceLiveVoice(state, input);
  if (input.type === "voice_intent") return { ...state, liveVoice: { ...state.liveVoice, note: intentNote(input) } };
  if (input.type === "voice_listening") {
    if (!state.liveVoice.on || state.sharing.kind !== "all" || state.phase === "idle") return state;
    return { ...state, liveVoice: { ...state.liveVoice, listening: true, note: "" } };
  }
  if (input.type === "voice_ready" || input.type === "voice_audio" || input.type === "voice_cut") return state; // consumed by native audio
  if (input.type === "voice_request" || input.type === "voice_steer") return state; // the controller sends them, as typed text
  if (input.type === "heard") return reduceHeard(state, input);
  if (input.type === "hands") return letGoOfPicture(reduceHands(state, input));
  // The bar takes clicks again before a question or an ending is shown.
  const ready = ENDS_HANDS.includes(input.type) && input.task === state.task && state.hands !== null ? { ...state, hands: null } : state;
  return letGoOfPicture(closeStaleConfirm(ready.confirm, reduceTaskEvent(ready, input)));
}

/**
 * A question is open only while it is asked, or paused on; once the task moves on, it and its picture go, and the
 * view it opened goes back to the one the person had.
 */
function closeStaleConfirm(before: ConfirmRequest | null, state: OverlayState): OverlayState {
  if (state.phase === "confirm" || (state.phase === "paused" && state.resumeTo === "confirm")) return state;
  const returnTo = before?.returnTo ?? null;
  const view = returnTo !== null && state.phase !== "idle" ? returnTo : state.view;
  if (state.confirm === null && view === state.view) return state;
  return { ...state, confirm: null, view };
}

function reduceLiveVoice(state: OverlayState, event: Extract<AgentEvent, { type: "live_voice" }>): OverlayState {
  // What the bridge says, even in Private mode: a line that says on while Private is chosen must show it is on.
  const { on } = event;
  // A cold bridge announces "off" before it processes the queued request. It can still be cancelled.
  const { opening } = state.liveVoice;
  if (opening && !on && !event.reason) return state;
  const provider = event.voice_provider ?? opening ?? (on && state.liveVoice.on ? state.liveVoice.provider : undefined);
  const liveVoice = {
    ...(provider ? { provider } : {}), on, listening: on && state.liveVoice.listening,
    connected: on && event.connected, spentUsd: event.spent_usd, note: event.reason,
  };
  return { ...state, micOn: on ? false : state.micOn, liveVoice };
}

/** What was heard and done, as the bar shows it: the user's words, then what voice did with them. */
function intentNote(event: Extract<AgentEvent, { type: "voice_intent" }>): string {
  const heard = event.heard === "" ? "" : `Heard "${event.heard}": `;
  const what = event.text === "" ? event.intent : `${event.intent} "${event.text}"`;
  return `${heard}${what}${event.done ? "" : ` (not done: ${event.note})`}`;
}
