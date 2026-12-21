import { el } from "./dom";
import { icon, type IconName } from "./icons";
import { elapsed, stepMeta } from "../core/format";
import {
  asksWithPicture,
  canAllow,
  partsToSee,
  type AskPart,
  guideComplete,
  HANDS_BUSY,
  isRunning,
  PICTURE_MAX_SIDE,
  takesSteering,
  type OverlayState,
  type Phase,
  type Steering,
} from "../core/overlayState";
import type { Intent } from "../core/intent";
import { isPreviewDataUrl, type Mode } from "../core/protocol";
import { NO_KEY_LABELS, type KeyLabels } from "../core/shortcuts";
import { blocksDictation, VOICE_UNAVAILABLE, type VoiceInfo } from "./voice";

export type { Intent };

export type Emit = (intent: Intent) => void;
export type Show = (state: OverlayState) => void;

/**
 * How the view tells what is within the panel's visible scroll area: where an element's top and bottom edges are,
 * in one set of coordinates for every element, and a way to look again once the page is laid out. A page that
 * cannot be seen at all (`hidden`: its window minimised, covered or on another Space) sees nothing, wherever its
 * parts are laid out; `onShown` says when it can be seen again.
 */
export interface Seeing {
  edges(node: Element): { top: number; bottom: number };
  later(run: () => void): void;
  hidden?(): boolean;
  onShown?(run: () => void): void;
  /** Says when the page stops being visible. */
  onHidden?(run: () => void): void;
  /** Milliseconds on a clock that only goes forward. */
  now(): number;
  /** Runs `run` once, `ms` from now. */
  after(ms: number, run: () => void): void;
}

const pageHidden = (): boolean => typeof document !== "undefined" && document.hidden;

/** Calls `run` once, the next time the page can be seen. */
function onceShown(run: () => void): void {
  const shown = (): void => {
    if (pageHidden()) return;
    document.removeEventListener("visibilitychange", shown);
    run();
  };
  document.addEventListener("visibilitychange", shown);
}

/** Runs `run` on the next frame, or on a timer if no frame comes first; once. */
function nextFrame(run: () => void): void {
  if (typeof requestAnimationFrame !== "function") {
    queueMicrotask(run);
    return;
  }
  // WebKit runs no animation frames in a page that is not on screen (seen in WKWebView offscreen,
  // qa/overlay-webkit), so a timer looks again too: whichever comes first, once.
  let done = false;
  const once = (): void => {
    if (done) return;
    done = true;
    run();
  };
  requestAnimationFrame(once);
  setTimeout(once, LOOK_AGAIN_MS);
}

export const PAGE_SEEING: Seeing = {
  edges: (node) => {
    const { top, bottom } = node.getBoundingClientRect();
    return { top, bottom };
  },
  // A hidden page waits until it can be seen: the timer must not count a covered window's parts as looked at.
  later: (run) => (pageHidden() ? onceShown(() => nextFrame(run)) : nextFrame(run)),
  hidden: pageHidden,
  onShown: (run) => {
    if (typeof document === "undefined") return;
    document.addEventListener("visibilitychange", () => {
      if (!pageHidden()) run();
    });
  },
  onHidden: (run) => {
    if (typeof document === "undefined") return;
    document.addEventListener("visibilitychange", () => {
      if (pageHidden()) run();
    });
  },
  now: () => (typeof performance !== "undefined" ? performance.now() : Date.now()),
  after: (ms, run) => void setTimeout(run, ms),
};

/** How long an edge of a question's part must stay in view, without a break, before it counts as seen. */
export const SEEN_AFTER_MS = 500;

/** How long the panel waits for a frame before looking again without one. */
export const LOOK_AGAIN_MS = 100;

type Tone = "blue" | "amber" | "green" | "red";

interface ButtonSpec {
  label: string;
  intent: Intent;
  primary?: boolean;
  /** Drawn as a small round button with this icon; the label becomes its accessible name. */
  icon?: IconName;
  /** The shortcut drawn on the button as a key cap. */
  key?: keyof KeyLabels;
}

const MODES: { mode: Mode; label: string; hint: string; key: keyof KeyLabels }[] = [
  { mode: "act", label: "Act", hint: "It clicks and types for you.", key: "modeAct" },
  { mode: "dry", label: "Dry run", hint: "It plans every step and shows them, but touches nothing.", key: "modeDry" },
  { mode: "guide", label: "Guide", hint: "It points at where to click, and you do the clicking.", key: "modeGuide" },
];

const EXPAND: ButtonSpec = { label: "Expand", intent: { type: "open" }, icon: "expand", key: "toggle" };
const PAUSE: ButtonSpec = { label: "Pause", intent: { type: "pause" }, key: "pause" };
const STOP: ButtonSpec = { label: "Stop", intent: { type: "stop" }, key: "stop" };
const RESUME: ButtonSpec = { label: "Resume", intent: { type: "resume" }, primary: true, key: "pause" };
const DISMISS: ButtonSpec = { label: "Dismiss", intent: { type: "dismiss" }, icon: "dismiss" };
const RETRY: ButtonSpec = { label: "Retry", intent: { type: "retry" }, key: "rerun" };
const FOLLOW_UP: ButtonSpec = { label: "Follow up", intent: { type: "open" }, key: "toggle" };

const TONES: Record<Phase, Tone> = {
  idle: "blue",
  prompt: "blue",
  thinking: "blue",
  working: "blue",
  guiding: "amber",
  paused: "amber",
  confirm: "amber",
  undone: "amber",
  done: "green",
  failed: "red",
};

const STATUS: Record<Phase, string> = {
  idle: "",
  prompt: "Ready",
  thinking: "Thinking",
  working: "Working",
  guiding: "Guide",
  paused: "Paused",
  confirm: "Waiting for you",
  undone: "Undone",
  done: "Done",
  failed: "Stopped",
};

// ---- small helpers that touch the page only when something really changed ----------------
// Each write to the page, even of the same value, is work for the browser and a chance to
// flicker, so every update below compares first.

function setText(node: Element, text: string): void {
  if (node.textContent !== text) node.textContent = text;
}

function setAttr(node: Element, name: string, value: string | null): void {
  if (node.getAttribute(name) === value) return;
  if (value === null) node.removeAttribute(name);
  else node.setAttribute(name, value);
}

function setShown(node: HTMLElement, shown: boolean): void {
  if (node.hidden === !shown) return;
  node.hidden = !shown;
}

/** Puts a key cap on a button, changes it, or takes it off; hidden from screen readers, which read the label. */
function setHint(button: HTMLElement, hint: string): void {
  let cap = button.querySelector("kbd");
  if (hint === "") return void cap?.remove();
  if (cap === null) {
    cap = el("kbd", { class: "key-hint", "aria-hidden": "true" });
    button.append(cap);
  }
  setText(cap, hint);
}

const hintOf = (spec: ButtonSpec, labels: KeyLabels): string => (spec.key === undefined ? "" : labels[spec.key]);

function buttonFor(spec: ButtonSpec, emit: Emit, hint: string): HTMLButtonElement {
  const attrs: Record<string, string> = { type: "button", class: spec.primary === true ? "btn primary" : "btn" };
  if (spec.icon !== undefined) attrs["aria-label"] = spec.label;
  const button = el("button", attrs, [spec.icon === undefined ? spec.label : icon(spec.icon)]);
  if (spec.icon !== undefined) button.classList.add("icon");
  setHint(button, hint);
  button.addEventListener("click", () => emit(spec.intent));
  return button;
}

/** A row of buttons that is redrawn only when the buttons or their keys change, never on a tick. */
class ButtonRow {
  readonly node: HTMLElement;
  private shown = "";

  constructor(
    private readonly emit: Emit,
    className: string,
  ) {
    this.node = el("span", { class: className });
  }

  update(specs: ButtonSpec[], labels: KeyLabels): void {
    const key = JSON.stringify(specs.map((spec) => [spec, hintOf(spec, labels)]));
    if (key === this.shown) return;
    this.shown = key;
    this.node.replaceChildren(...specs.map((spec) => buttonFor(spec, this.emit, hintOf(spec, labels))));
  }
}

/** A child that is in the page only while it has something to say, so tests and screen readers see none. */
class Optional {
  constructor(
    private readonly parent: HTMLElement,
    readonly node: HTMLElement,
    private readonly before: () => Node | null,
  ) {}

  update(text: string): void {
    if (text === "") {
      if (this.node.isConnected || this.node.parentNode !== null) this.node.remove();
      return;
    }
    setText(this.node, text);
    if (this.node.parentNode !== this.parent) this.parent.insertBefore(this.node, this.before());
  }
}

const PREVIEW_ALT = "The area the clicks are limited to";
export const PICTURE_MISSING = "No picture of the area could be shown, so this cannot be allowed.";
export const OPEN_TO_REVIEW = "Open the panel to review";
const BRIDGE_LABEL = "openSkydive";
const SCREEN_TEXT_LABEL = "Text in the area, as read from your window";
const TARGET_LABEL = "The assistant describes it as";
/** The scroll hint, naming the question's own allow button. */
export const scrollHint = (allow: string, way: "up" | "down" | ""): string =>
  `Scroll${way === "" ? "" : ` ${way}`} to see the whole question; ${allow} appears once you have.`;
export const SHOW_REST = "Show the rest";
/** How much of the last visible page "Show the rest" keeps in view, so the reader does not lose their place. */
const PAGE_OVERLAP = 24;

/** The picture an open question may carry; nothing else ever becomes its `src`. */
function confirmPreview(state: OverlayState): string {
  const confirm = state.phase === "confirm" ? state.confirm : null;
  if (confirm === null || confirm.picture === "missing") return "";
  return isPreviewDataUrl(confirm.preview) ? confirm.preview : "";
}

const fitsOnScreen = (image: HTMLImageElement): boolean =>
  image.naturalWidth > 0 &&
  image.naturalHeight > 0 &&
  image.naturalWidth <= PICTURE_MAX_SIDE &&
  image.naturalHeight <= PICTURE_MAX_SIDE;

/**
 * A question's picture, under the question and never over its buttons. It says whether it could be drawn:
 * only a picture that loaded, at most `PICTURE_MAX_SIDE` pixels each way, counts as shown.
 * It is in the page only while the question is open; once it closes the picture is let go.
 */
class Preview {
  readonly node: HTMLElement;
  /** The picture drawn now, if any. */
  image: HTMLImageElement | null = null;
  private shown = "";

  constructor(
    private readonly parent: HTMLElement,
    private readonly before: () => Node | null,
    private readonly report: (id: string, shown: boolean) => void,
  ) {
    this.node = el("div", { class: "preview" });
  }

  update(source: string, id: string): void {
    if (source === "") {
      this.node.remove();
      this.image?.removeAttribute("src");
      this.image = null;
      this.shown = "";
      return;
    }
    const key = `${id}\n${source}`;
    if (key !== this.shown) {
      this.image?.removeAttribute("src");
      // A new image for each question, so a late answer from an earlier one names that one's id.
      const image = el("img", { alt: PREVIEW_ALT, "data-part": "preview", draggable: "false" });
      // A picture let go of since says nothing: only the one in the page now can be shown.
      image.addEventListener("load", () => this.image === image && this.report(id, fitsOnScreen(image)));
      image.addEventListener("error", () => this.image === image && this.report(id, false));
      image.setAttribute("src", source);
      this.node.replaceChildren(image);
      this.image = image;
      this.shown = key;
    }
    if (this.node.parentNode !== this.parent) this.parent.insertBefore(this.node, this.before());
  }
}

/**
 * Which parts of a picture question have been within the panel's visible scroll area: a part counts once its top
 * edge and its bottom edge have each stayed inside it for `SEEN_AFTER_MS` without a break, at the same time or as the
 * person scrolled, so a part taller than the area counts once it was scrolled through. An edge that leaves the area,
 * or a page that stops being visible, starts the edge's wait again; scrolling that keeps it inside does not. Parts in
 * view together wait together. The question's buttons, which stay at the bottom of the area, cover what is under
 * them. A part, or an area, with no height is not seen.
 */
class SeenParts {
  private id = "";
  private wanted: [AskPart, HTMLElement][] = [];
  private readonly edges = new Map<AskPart, { top: boolean; bottom: boolean }>();
  /** Since when each edge not yet seen has been inside the area without a break. */
  private readonly since = new Map<AskPart, { top: number | null; bottom: number | null }>();
  /** When the next look for an edge's wait to end is due, if one is. */
  private dueAt: number | null = null;
  private waiting = false;
  /** The question whose parts were last looked for on a page that could be seen and was laid out. */
  private looked = "";

  constructor(
    private readonly scroller: HTMLElement,
    private readonly cover: HTMLElement,
    private readonly seeing: Seeing,
    private readonly report: (id: string, part: AskPart) => void,
    private readonly checked: () => void,
  ) {
    scroller.addEventListener("scroll", () => this.check(), { passive: true });
    if (typeof ResizeObserver === "function") {
      // The area, what it holds (steps unfolding, a turn added) and the pinned footer: content can move with no scroll
      // and no change to the area's own size.
      const sizes = new ResizeObserver(() => this.check());
      for (const node of [scroller, cover, ...scroller.children]) sizes.observe(node);
    }
    seeing.onShown?.(() => this.check());
    seeing.onHidden?.(() => this.since.clear());
  }

  /** Watches these parts of the question `id`, those not seen yet; for another question, from the start. */
  watch(id: string, parts: [AskPart, HTMLElement][]): void {
    if (id !== this.id) {
      this.edges.clear();
      this.since.clear();
      this.looked = "";
    }
    this.id = id;
    this.wanted = parts;
    if (id === "" || parts.length === 0 || this.waiting) return;
    this.waiting = true;
    this.seeing.later(() => {
      this.waiting = false;
      this.check();
    });
  }

  /** Looks now: the view moved content (steps folded or unfolded) and a part may have left the area or come in. */
  relook(): void {
    this.check();
  }

  /** The question left the panel: whatever was seen of it counts for nothing. */
  forget(): void {
    this.watch("", []);
  }

  /** True once the parts of the question `id` have been looked for at least once, on a page that could be seen. */
  hasLooked(id: string): boolean {
    return id !== "" && this.looked === id;
  }

  /**
   * The visible band: the scroll area above the footer pinned over its bottom. A footer that covers the whole area
   * leaves no band (null), as does an area with no height.
   */
  private band(): { top: number; bottom: number } | null {
    const area = this.seeing.edges(this.scroller);
    const cover = this.seeing.edges(this.cover);
    const covers = cover.bottom > cover.top && cover.bottom > area.top;
    const bottom = covers ? Math.min(area.bottom, Math.max(area.top, cover.top)) : area.bottom;
    return bottom - area.top > 0 ? { top: area.top, bottom } : null;
  }

  /**
   * How far to scroll, up (negative) or down, to bring the first part not yet seen, in the page's order, towards
   * view: at most one band's height less `overlap`, and within `room` (how far the area can scroll each way).
   * 0 when every part was seen or none can be brought nearer. It only measures: seeing is still `check`'s alone.
   */
  towardUnseen(room: { up: number; down: number }, overlap: number): number {
    const band = this.band();
    if (band === null) return 0;
    const page = Math.max(band.bottom - band.top - overlap, overlap);
    const margin = Math.min(8, (band.bottom - band.top) / 4);
    const parts = this.wanted
      .map(([part, node]) => ({ seen: this.edges.get(part) ?? { top: false, bottom: false }, box: this.seeing.edges(node) }))
      .filter(({ seen, box }) => !(seen.top && seen.bottom) && box.bottom - box.top > 0)
      .sort((a, b) => a.box.top - b.box.top);
    for (const { seen, box } of parts) {
      const missing = [!seen.top ? box.top : null, !seen.bottom ? box.bottom : null].filter((y): y is number => y !== null);
      let delta = 0;
      if (missing.some((y) => y > band.bottom)) {
        // Below: bring its bottom edge in, but not its top edge out if that is not seen yet.
        delta = box.bottom - band.bottom + margin;
        if (!seen.top) delta = Math.min(delta, box.top - band.top - margin);
      } else if (missing.some((y) => y < band.top)) {
        // Above: bring its top edge in, but not its bottom edge out if that is not seen yet.
        delta = box.top - band.top - margin;
        if (!seen.bottom) delta = Math.max(delta, box.bottom - band.bottom + margin);
      }
      const moved = Math.max(-Math.min(page, room.up), Math.min(delta, page, room.down));
      if (Math.abs(moved) >= 1) return moved;
    }
    return 0;
  }

  /**
   * True while every part not yet seen has each of its unseen edges inside the area, only waiting for its time: there
   * is nothing to scroll to.
   */
  onlyWaiting(): boolean {
    const parts = this.wanted.filter(([part]) => {
      const seen = this.edges.get(part);
      return !(seen?.top === true && seen.bottom === true);
    });
    return (
      parts.length > 0 &&
      parts.every(([part]) => {
        const seen = this.edges.get(part) ?? { top: false, bottom: false };
        const since = this.since.get(part) ?? { top: null, bottom: null };
        return (seen.top || since.top !== null) && (seen.bottom || since.bottom !== null);
      })
    );
  }

  private check(): void {
    if (this.id === "" || this.wanted.length === 0) return;
    // Nothing on a page that cannot be seen has been looked at, however it is laid out, and no wait goes on.
    if (this.seeing.hidden?.() === true) {
      this.since.clear();
      return;
    }
    const band = this.band();
    if (band === null) {
      this.since.clear();
      return;
    }
    this.looked = this.id;
    const now = this.seeing.now();
    const inside = (y: number): boolean => y >= band.top - 1 && y <= band.bottom + 1;
    let due: number | null = null;
    /** Whether an edge not yet seen has now stayed inside long enough; starts or ends its wait. */
    const stayed = (edge: number, from: number | null, set: (at: number | null) => void): boolean => {
      if (!inside(edge)) {
        // Gone, at some moment since the last look: when is not known (a scroll event or a timer can come late), so
        // however long ago its wait began, it does not count, and its wait starts again.
        set(null);
        return false;
      }
      const start = from ?? now;
      set(start);
      if (now - start >= SEEN_AFTER_MS) return true;
      due = Math.min(due ?? Infinity, start + SEEN_AFTER_MS);
      return false;
    };
    for (const [part, node] of this.wanted) {
      const { top, bottom: end } = this.seeing.edges(node);
      const seen = this.edges.get(part) ?? { top: false, bottom: false };
      const since = this.since.get(part) ?? { top: null, bottom: null };
      if (end - top <= 0) {
        this.since.delete(part);
        continue;
      }
      if (!seen.top) seen.top = stayed(top, since.top, (at) => (since.top = at));
      if (!seen.bottom) seen.bottom = stayed(end, since.bottom, (at) => (since.bottom = at));
      this.edges.set(part, seen);
      this.since.set(part, since);
      if (seen.top && seen.bottom) this.report(this.id, part);
    }
    this.lookAgainAt(due);
    this.checked();
  }

  /** Looks again when the earliest wait in progress ends, unless a look is already due by then. */
  private lookAgainAt(due: number | null): void {
    if (due === null || (this.dueAt !== null && this.dueAt <= due)) return;
    this.dueAt = due;
    this.seeing.after(Math.max(0, due - this.seeing.now()), () => {
      if (this.dueAt === due) this.dueAt = null;
      this.check();
    });
  }
}

/** A labelled part of a question: who says it, then what is said, always as plain text. */
class AskBlock {
  readonly node: HTMLElement;
  private readonly label: HTMLElement;

  constructor(
    part: string,
    label: string,
    readonly body: HTMLElement,
  ) {
    this.label = el("span", { class: "ask-label" }, [label]);
    this.node = el("div", { class: `ask-block ${part}`, "data-part": part }, [this.label, body]);
  }

  labelShown(shown: boolean): void {
    setShown(this.label, shown);
  }
}

const firstLine = (text: string): string => text.split("\n")[0] ?? "";

function guideMeta(state: OverlayState): string {
  const guide = state.guide;
  if (guide === null) return "";
  return guide.total > 0 ? `Guide · ${guide.n} of ${guide.total}` : `Guide · step ${guide.n}`;
}

function isLastGuide(state: OverlayState): boolean {
  if (state.guide === null) return true;
  return guideComplete(state) && state.guideIndex >= state.guides.length - 1;
}

const guideButton = (state: OverlayState): ButtonSpec => ({
  label: isLastGuide(state) ? "Done" : "Next",
  intent: { type: "guideNext" },
  primary: true,
});

const SKIP: ButtonSpec = { label: "Skip", intent: { type: "answer", allow: false }, key: "skip" };

/** Allow is offered only when the question may be allowed now: a picture question waits for its picture. */
const answerButtons = (state: OverlayState): ButtonSpec[] =>
  canAllow(state)
    ? [{ label: state.confirm?.allow ?? "Allow", intent: { type: "answer", allow: true }, primary: true, key: "allow" }, SKIP]
    : [SKIP];

// ---- cloud voice -------------------------------------------------------------------------------

export const CLOUD_ON = "Cloud voice on";
export const CLOUD_PRIVATE = "Cloud voice is off in Private mode";

/** The active destination and the provider's cost or budget reservation. */
export function cloudLine(state: OverlayState): string {
  const { liveVoice } = state;
  if (liveVoice.opening === "gpt-live") return "Starting GPT-Live with OpenAI. Click Cloud voice to cancel.";
  if (!liveVoice.on) return liveVoice.note;
  if (liveVoice.provider === "gpt-live") {
    const status = state.sharing.kind !== "all" ? "Turning off cloud voice for Private mode."
      : !liveVoice.listening ? "Waiting for microphone access."
      : liveVoice.connected ? "OpenAI receives all microphone audio."
      : `Microphone on. ${liveVoice.note || "Connecting to OpenAI…"}`;
    const budget = liveVoice.spentUsd > 0 ? ` $${liveVoice.spentUsd.toFixed(2)} reserved in your voice budget.` : "";
    return `GPT-Live · ${status}${budget}`;
  }
  if (!liveVoice.listening) return liveVoice.note || "Please wait for microphone access. Allow it in System Settings if prompted.";
  const spent = `$${liveVoice.spentUsd.toFixed(2)} so far`;
  const where = liveVoice.provider === "qwen"
    ? "your microphone is on. Speech goes to Qwen, billed to your DashScope key"
    : "your microphone is on. Speech goes to Gemini, billed to your Gemini key";
  return `${CLOUD_ON}: ${where}, ${spent}.${liveVoice.note === "" ? "" : ` ${liveVoice.note}`}`;
}

// ---- the pill ---------------------------------------------------------------------------------

interface PillLine {
  title: string;
  meta: string;
  tag: string;
  buttons: ButtonSpec[];
}

/** Which app the running task shares, when Private mode limits it to one. */
function sharingLabel(state: OverlayState): string {
  return state.shared === null || !isRunning(state.phase) ? "" : `Sharing: ${state.shared}`;
}

/** The pill's tag names the shared app unless the line has a tag of its own. */
function withSharing(line: PillLine, state: OverlayState): PillLine {
  return line.tag === "" ? { ...line, tag: sharingLabel(state) } : line;
}

function pillLine(state: OverlayState): PillLine {
  const line = phaseLine(state);
  // A failed restore is shown over everything, the bar may not take clicks; but a question keeps its title, the
  // notice going under it.
  if (state.handsNotice !== "") {
    return state.phase === "confirm" ? { ...line, meta: state.handsNotice } : { ...line, title: state.handsNotice, meta: "" };
  }
  // The pill cannot be clicked while the bar lets clicks through: it offers no buttons, only the stop key.
  if (state.hands !== null) return { title: HANDS_BUSY, meta: "", tag: "", buttons: [] };
  return line;
}

function phaseLine(state: OverlayState): PillLine {
  const meta = state.step === null ? "" : stepMeta(state.step.n, state.elapsedMs);
  switch (state.phase) {
    case "idle":
    case "prompt":
    case "thinking":
      return { title: "Thinking", meta: "", tag: "", buttons: [EXPAND, STOP] };
    case "working":
      return {
        title: state.step?.title ?? "Working",
        meta,
        tag: state.step?.dry === true ? "Dry run" : "",
        buttons: [EXPAND, PAUSE, STOP],
      };
    case "guiding":
      return { title: state.guide?.title ?? "", meta: guideMeta(state), tag: "", buttons: [guideButton(state), STOP] };
    case "paused":
      return { title: state.message, meta: "", tag: "", buttons: state.resumable ? [RESUME, STOP] : [EXPAND, STOP] };
    case "confirm":
      // A question with a picture is answered in the panel only: the pill can show neither it nor its allow.
      if (asksWithPicture(state)) return { title: OPEN_TO_REVIEW, meta: "", tag: "", buttons: [EXPAND, SKIP] };
      return { title: state.confirm?.question ?? "", meta: "", tag: "", buttons: answerButtons(state) };
    case "undone":
      return { title: state.message, meta: "Undone", tag: "", buttons: [EXPAND, STOP] };
    case "done":
      return { title: firstLine(state.message), meta: "", tag: "", buttons: [FOLLOW_UP, DISMISS] };
    case "failed":
      return { title: firstLine(state.message), meta: state.detail, tag: "", buttons: [RETRY, EXPAND, DISMISS] };
  }
}

/** One steady line at a fixed width: it is built once and only its words change. */
class Pill {
  readonly node: HTMLElement;
  private readonly row: HTMLElement;
  private readonly dot: HTMLElement;
  private readonly title: HTMLElement;
  private readonly tag: Optional;
  private readonly meta: Optional;
  private readonly buttons: ButtonRow;
  private readonly cloud: HTMLElement;

  constructor(emit: Emit) {
    this.cloud = el("span", { class: "cloud-badge", "data-part": "cloud-badge", role: "status" }, [CLOUD_ON]);
    this.dot = el("span", { class: "dot" });
    this.title = el("span", { class: "title", "data-part": "title" });
    this.buttons = new ButtonRow(emit, "actions");
    const grip = el("span", { class: "grip", "aria-hidden": "true" });
    this.row = el("div", { class: "pill-row" }, [grip, this.cloud, this.dot, this.title, this.buttons.node]);
    this.tag = new Optional(this.row, el("span", { class: "tag", "data-part": "tag" }), () => this.title);
    this.meta = new Optional(this.row, el("span", { class: "meta", "data-part": "meta" }), () => this.buttons.node);
    this.node = el("div", { class: "glass pill", "data-part": "pill", role: "status" }, [this.row]);
  }

  /** The pill never has the keyboard, so it shows only the keys that work from any app. */
  update(state: OverlayState, labels: KeyLabels): void {
    const line = withSharing(pillLine(state), state);
    const badge = state.liveVoice.provider === "gpt-live" ? "OpenAI · live mic" : CLOUD_ON;
    setText(this.cloud, state.liveVoice.listening ? badge : "Starting voice…");
    setShown(this.cloud, state.liveVoice.on || state.liveVoice.opening === "gpt-live");
    setAttr(this.dot, "data-tone", TONES[state.phase]);
    setText(this.title, line.title);
    setAttr(this.title, "title", line.title);
    this.tag.update(line.tag);
    this.meta.update(line.meta);
    this.buttons.update(line.buttons, { ...NO_KEY_LABELS, toggle: labels.toggle, stop: labels.stop });
  }
}

// ---- the panel --------------------------------------------------------------------------------

const TAKES_REQUEST: readonly Phase[] = ["prompt", "done", "failed"];

/** What the panel says of the last new instruction typed while the task works. */
export function steerNote(state: OverlayState): string {
  const { steering } = state;
  if (steering?.state === "ended") return "The task ended before your change reached it. Press Enter to send it as a follow-up.";
  if (steering === null || !isRunning(state.phase)) return "";
  switch (steering.state) {
    case "sending":
      return "Sending your change…";
    case "taken":
      return state.phase === "paused"
        ? "Got it. The agent reads this once it goes on."
        : "Got it. The agent changes course before its next step.";
    case "read":
      return "The agent has your change.";
    case "not_taken":
      return "The agent didn't take this change: it can't change course while it works, or it was finishing. Your words are back in the box: stop the task and run them, or send them once it ends.";
  }
}

function placeholder(state: OverlayState, voice: boolean): string {
  if (isRunning(state.phase)) return takesSteering(state) ? "Change course: type and press Enter" : "Working…";
  if (state.phase !== "prompt") return "Follow up";
  if (!voice) return "Type what to do (voice is not available here)";
  return state.micOn ? "Say or type what to do" : "Type what to do (mic is off, click the mic to turn it on)";
}

interface StepLine {
  title: string;
  dry: boolean;
  /** Which step this is; `null` for a new instruction the agent read. */
  step: number | null;
}

/** The steps, with each new instruction the agent read after the steps that came before it. */
export function stepLines(state: OverlayState): StepLine[] {
  const lines: StepLine[] = [];
  const read = state.instructions.filter((given) => given.after !== null);
  const instructionsAfter = (count: number): void => {
    for (const given of read) if (given.after === count) lines.push({ title: `New instruction: ${given.text}`, dry: false, step: null });
  };
  instructionsAfter(0);
  state.steps.forEach((step, i) => {
    lines.push({ title: step.title, dry: step.dry, step: i });
    instructionsAfter(i + 1);
  });
  return lines;
}

/** The whole task: the input on top, then the conversation so far, the steps and the answer. */
class Panel {
  readonly node: HTMLElement;
  private readonly dot: HTMLElement;
  private readonly status: HTMLElement;
  /** Buttons built once, whose key caps follow the bindings. */
  private readonly hinted: [HTMLElement, keyof KeyLabels][] = [];
  private readonly input: HTMLInputElement;
  private readonly mic: HTMLButtonElement;
  private readonly cloudProvider: HTMLSelectElement;
  private readonly cloudSwitch: HTMLButtonElement;
  private readonly cloudNote: HTMLElement;
  private readonly cloudScreen: HTMLElement;
  private readonly cloudPreview: HTMLElement;
  private readonly cloudContinuous: HTMLInputElement;
  private readonly cloudScreenTask: HTMLInputElement;
  private readonly cloudScreenIdle: HTMLInputElement;
  private readonly cloudTaskHint: HTMLElement;
  private readonly cloudIdleHint: HTMLElement;
  private readonly run: HTMLButtonElement;
  private readonly modesRow: HTMLElement;
  private readonly modes = new Map<Mode, HTMLButtonElement>();
  private readonly modeHint: HTMLElement;
  private readonly voiceNote: HTMLElement;
  private readonly steerNote: HTMLElement;
  /** The instruction last drawn: the input is cleared as it is sent, and given its words back if not taken. */
  private shownSteering: Steering | null = null;
  private readonly turns: HTMLOListElement;
  private readonly now: HTMLElement;
  private readonly request: HTMLElement;
  private readonly elapsed: HTMLElement;
  private readonly sharing: HTMLElement;
  private readonly nowButtons: ButtonRow;
  private readonly steps: HTMLOListElement;
  private readonly ask: HTMLElement;
  private readonly question: HTMLElement;
  private readonly questionBlock: AskBlock;
  private readonly askPreview: Preview;
  private readonly pictureMissing: HTMLElement;
  private readonly screenText: AskBlock;
  private readonly target: AskBlock;
  private readonly askButtons: ButtonRow;
  /** The question's footer, pinned at the bottom of the panel body: the scroll hint over the answer buttons. */
  private readonly askFoot: HTMLElement;
  private readonly scrollHint: HTMLElement;
  private readonly scrollHintText: HTMLElement;
  /**
   * What a screen reader is told about scrolling: a live region that stays in the footer, so the hint coming and going
   * with the same words (a part only waiting in view, then leaving) is not said again; only new words are.
   */
  private readonly scrollHintSaid: HTMLElement;
  /** The question the words in `scrollHintSaid` are about. */
  private scrollHintSaidFor = "";
  /**
   * The question whose Show the rest had the keyboard focus when its hint went for a while: it gets the focus back when
   * the hint comes back for that same question, never for another.
   */
  private showRestFocusLentFor = "";
  private readonly showRest: HTMLButtonElement;
  private readonly body: HTMLElement;
  private readonly seenParts: SeenParts;
  /** The requests in the history the person unfolded while this question is open. */
  private readonly unfolded = new Set<number>();
  /** Each history row's "Show all", in the page only while its request is cut off or unfolded. */
  private readonly more: HTMLButtonElement[] = [];
  private unfoldedFor = "";
  /** "Show all steps" under the last step while a question is open, and the question it was unfolded for. */
  private readonly stepsMore: HTMLButtonElement;
  private stepsUnfoldedFor = "";
  private last: OverlayState | null = null;
  private readonly result: HTMLElement;
  private readonly answer: HTMLElement;
  private readonly detail: HTMLElement;
  private readonly resultButtons: ButtonRow;
  private shownDraft = "";
  private shownTurns = -1;
  private phase: Phase = "idle";

  constructor(
    emit: Emit,
    private readonly voice: VoiceInfo,
    private readonly seeing: Seeing,
  ) {
    this.dot = el("span", { class: "dot" });
    this.status = el("span", { class: "status", "data-part": "status" });
    const headButton = (spec: ButtonSpec & { key: keyof KeyLabels }): HTMLButtonElement => {
      const button = buttonFor(spec, emit, "");
      this.hinted.push([button, spec.key]);
      return button;
    };
    const head = el("div", { class: "panel-head" }, [
      this.dot,
      this.status,
      headButton({ label: "History", intent: { type: "openPane", pane: "history" }, key: "history" }),
      headButton({ label: "Settings", intent: { type: "openPane", pane: "models" }, key: "settings" }),
      headButton({ label: "Collapse", intent: { type: "close" }, icon: "collapse", key: "toggle" }),
    ]);

    this.input = el("input", { type: "text", class: "field", "data-part": "input", autocomplete: "off", spellcheck: "false" });
    this.input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") emit({ type: "submit", text: this.input.value });
      if (event.key === "Escape") emit({ type: "close" });
    });
    this.mic = el("button", { type: "button", class: "btn icon mic", "aria-label": "Microphone" }, [icon("mic")]);
    this.mic.addEventListener("click", () => emit({ type: "toggleMic" }));
    this.hinted.push([this.mic, "mic"]);
    this.voiceNote = el("p", { class: "voice-note", "data-part": "voice-note", role: "status" });
    this.steerNote = el("p", { class: "voice-note", "data-part": "steer-note", role: "status" });
    // Off until the person clicks it: no remote request, shortcut or spoken word turns it on.
    this.cloudSwitch = el("button", { type: "button", class: "btn cloud-switch", "data-part": "cloud-switch" }, ["Cloud voice"]);
    this.cloudProvider = el("select", { "aria-label": "Cloud voice provider", "data-part": "cloud-provider" }, [
      el("option", { value: "gemini" }, ["Gemini"]), el("option", { value: "qwen", title: "Requires speech. Silent screen tasks are unavailable." }, ["Qwen · voice"]),
      el("option", { value: "gpt-live" }, ["GPT-Live-1.2 · Preview"]),
    ]);
    this.cloudContinuous = el("input", { type: "checkbox", "data-part": "cloud-continuous" });
    this.cloudPreview = el("div", { class: "cloud-preview" }, [
      el("strong", {}, ["GPT-Live-1.2 preview"]),
      " · Talk in real time and optionally share your screen. GPT-Live cannot control your desktop.",
      el("div", {}, ["When you speak, the app stops playback and pauses any running task. Click Resume to continue."]),
      el("div", { class: "cloud-rates" }, ["Billed by time, up to 60 seconds per session. $0.05/min for audio or $0.07/min with video."]),
      el("label", { class: "cloud-consent" }, [
        this.cloudContinuous, "I agree to send all microphone audio to OpenAI continuously, including pauses and short commands.",
      ]),
    ]);
    const pictureSwitch = (part: string, label: string): [HTMLElement, HTMLInputElement, HTMLElement] => {
      const box = el("input", { type: "checkbox", "data-part": part });
      const hint = el("span", { class: "cloud-screen-hint" });
      return [el("label", { class: "cloud-screen-option" }, [box, ` ${label}`, hint]), box, hint];
    };
    const [taskOption, taskBox, taskHint] = pictureSwitch("cloud-screen-task", "Show the task's window");
    const [idleOption, idleBox, idleHint] = pictureSwitch("cloud-screen-idle", "Show my screen when no task runs");
    this.cloudScreenTask = taskBox;
    this.cloudScreenIdle = idleBox;
    this.cloudTaskHint = taskHint;
    this.cloudIdleHint = idleHint;
    this.cloudScreen = el("div", { class: "cloud-screen", "data-part": "cloud-screen" }, [this.cloudPreview, taskOption, idleOption]);
    this.cloudScreen.hidden = true;
    this.cloudProvider.addEventListener("change", () => {
      this.resetCloudPermissions();
      if (this.last) this.updateCloudVoice(this.last);
    });
    this.cloudContinuous.addEventListener("change", () => {
      if (this.last) this.updateCloudVoice(this.last);
    });
    this.cloudSwitch.addEventListener("click", () => {
      const provider = this.cloudProvider.value;
      if (this.last?.liveVoice.on || this.last?.liveVoice.opening || provider === "gemini") return emit({ type: "toggleLiveVoice" });
      if (provider !== "gpt-live" && provider !== "qwen") return;
      emit({
        type: "toggleLiveVoice", provider, screen: taskBox.checked, screenIdle: idleBox.checked,
        ...(provider === "gpt-live" ? { continuous: this.cloudContinuous.checked } : {}),
      });
    });
    this.cloudNote = el("p", { class: "cloud-note", "data-part": "cloud-note", role: "status" });
    this.run = el("button", { type: "button", class: "btn primary" }, ["Run"]);
    this.run.addEventListener("click", () => emit({ type: "submit", text: this.input.value }));
    const segments = MODES.map(({ mode, label, hint, key }) => {
      const button = el("button", { type: "button", class: "segment", title: hint }, [label]);
      button.addEventListener("click", () => emit({ type: "setMode", mode }));
      this.modes.set(mode, button);
      this.hinted.push([button, key]);
      return button;
    });
    this.modeHint = el("span", { class: "mode-hint", "data-part": "mode-hint" });
    this.modesRow = el("div", { class: "row mode-row" }, [
      el("div", { class: "modes", role: "group", "aria-label": "Mode" }, segments),
      this.modeHint,
    ]);

    this.turns = el("ol", { class: "turns", "data-part": "turns" });
    this.request = el("span", { class: "request", "data-part": "request" });
    this.elapsed = el("span", { class: "elapsed", "data-part": "elapsed" });
    this.sharing = el("span", { class: "tag", "data-part": "sharing" });
    this.nowButtons = new ButtonRow(emit, "actions");
    this.steps = el("ol", { class: "steps", "data-part": "steps" });
    this.stepsMore = el("button", { type: "button", class: "turn-more steps-more", "data-part": "steps-more", "aria-expanded": "false" });
    this.stepsMore.addEventListener("click", () => {
      const id = this.last?.phase === "confirm" ? (this.last.confirm?.id ?? "") : "";
      this.stepsUnfoldedFor = this.stepsUnfoldedFor === id ? "" : id;
      if (this.last !== null) this.updateSteps(this.last, isRunning(this.last.phase));
      this.seenParts.relook();
    });
    // Focusable only from code: where the keyboard focus goes when Show the rest goes, never an answer button.
    this.question = el("p", { class: "question", "data-part": "question", tabindex: "-1" });
    this.questionBlock = new AskBlock("question-block", BRIDGE_LABEL, this.question);
    this.pictureMissing = el("p", { class: "picture-missing", "data-part": "picture-missing", role: "alert" }, [PICTURE_MISSING]);
    this.screenText = new AskBlock("screen-text", SCREEN_TEXT_LABEL, el("ul", { class: "screen-lines" }));
    this.target = new AskBlock("target", TARGET_LABEL, el("p", { class: "target-text" }));
    this.askButtons = new ButtonRow(emit, "actions");
    // "Show the rest" only scrolls: it sits in the hint's own line, above the answer buttons and at the opposite
    // end from where Allow appears, and the line goes when Allow comes, so pressing it again never lands on Allow.
    this.showRest = el("button", { type: "button", class: "btn show-rest", "data-part": "show-rest" }, [SHOW_REST]);
    this.showRest.addEventListener("click", () => this.showUnseen());
    // The visible words are hidden from screen readers, which hear them from `scrollHintSaid` instead.
    this.scrollHintText = el("span", { class: "scroll-hint-text", "aria-hidden": "true" });
    this.scrollHint = el("div", { class: "scroll-hint", "data-part": "scroll-hint" }, [this.scrollHintText, this.showRest]);
    this.scrollHintSaid = el("p", { class: "sr-only", "data-part": "scroll-hint-said", role: "status" });
    this.askFoot = el("div", { class: "ask-foot", "data-part": "ask-foot" }, [this.askButtons.node, this.scrollHintSaid]);
    this.ask = el("div", { class: "ask", "data-part": "ask" }, [
      this.questionBlock.node,
      this.pictureMissing,
      this.screenText.node,
      this.target.node,
      this.askFoot,
    ]);
    this.askPreview = new Preview(this.ask, () => this.pictureMissing, (id, shown) => emit({ type: "picture", id, shown }));
    this.answer = el("p", { class: "answer", "data-part": "answer" });
    this.detail = el("p", { class: "detail", "data-part": "detail" });
    this.resultButtons = new ButtonRow(emit, "actions");
    this.result = el("div", { class: "result" }, [this.answer, this.detail, this.resultButtons.node]);
    this.now = el("section", { class: "now", "data-part": "now" }, [
      el("div", { class: "now-head" }, [this.request, this.sharing, this.elapsed, this.nowButtons.node]),
      this.steps,
      this.stepsMore,
      this.ask,
      this.result,
    ]);
    const body = el("div", { class: "panel-body", "data-part": "panel-body" }, [this.turns, this.now]);
    this.body = body;
    this.seenParts = new SeenParts(
      body,
      this.askFoot,
      seeing,
      (id, part) => emit({ type: "seen", id, part }),
      () => this.updateScrollHint(),
    );
    body.addEventListener("scroll", () => this.updateScrollHint(), { passive: true });

    this.node = el("div", { class: "glass panel", "data-part": "panel" }, [
      head,
      el("div", { class: "row" }, [this.mic, this.cloudProvider, this.cloudSwitch, this.input, this.run]),
      this.cloudScreen,
      this.cloudNote,
      this.voiceNote,
      this.steerNote,
      this.modesRow,
      body,
    ]);
  }

  update(state: OverlayState, labels: KeyLabels): void {
    setAttr(this.dot, "data-tone", TONES[state.phase]);
    setText(this.status, STATUS[state.phase]);
    // A mic that cannot listen carries no key cap.
    for (const [button, key] of this.hinted) setHint(button, button === this.mic && !this.voice.available ? "" : labels[key]);
    const previous = this.last?.liveVoice;
    const wasPreview = previous?.opening === "gpt-live" || (previous?.on && previous.provider === "gpt-live");
    if (wasPreview && !state.liveVoice.on && !state.liveVoice.opening) this.resetCloudPermissions();
    this.last = state;
    this.updateInput(state);
    this.updateTurns(state);
    this.updateNow(state, labels);
    this.phase = state.phase;
  }

  focus(): void {
    this.input.focus();
  }

  /** Lets go of a question's picture while the panel is not on screen. */
  dropPreview(): void {
    this.askPreview.update("", "");
    this.seenParts.forget();
  }

  resetCloudPermissions(): void {
    this.cloudContinuous.checked = this.cloudScreenTask.checked = this.cloudScreenIdle.checked = false;
  }

  private updateCloudVoice(state: OverlayState): void {
    const { on, opening } = state.liveVoice;
    const provider = opening ?? state.liveVoice.provider;
    const shared = state.sharing.kind === "all";
    const active = on || opening !== undefined;
    if (!shared || (active && provider && provider !== this.cloudProvider.value)) this.resetCloudPermissions();
    if (active && provider) this.cloudProvider.value = provider;
    const gpt = this.cloudProvider.value === "gpt-live";
    const qwen = this.cloudProvider.value === "qwen";
    const fixed = active || !shared || isRunning(state.phase);
    this.cloudProvider.disabled = fixed;
    this.cloudContinuous.disabled = this.cloudScreenTask.disabled = this.cloudScreenIdle.disabled = fixed;
    // The person can always stop a session, even when the permissions have just been cleared.
    this.cloudSwitch.disabled = !active && (fixed || (gpt && !this.cloudContinuous.checked));
    setAttr(this.cloudSwitch, "aria-pressed", String(on));
    const title = gpt ? "Continuously send microphone audio to OpenAI" : `Use your microphone and send speech to ${qwen ? "Qwen" : "Gemini"}`;
    setAttr(this.cloudSwitch, "title", opening ? "Cancel cloud voice" : on ? "Turn off cloud voice" : shared ? title : CLOUD_PRIVATE);
    setShown(this.cloudScreen, shared && (gpt || qwen));
    setShown(this.cloudPreview, gpt);
    setText(this.cloudTaskHint, gpt
      ? "While a task runs, send OpenAI up to 1 frame per second of the task’s window."
      : "With each sentence you say while a task runs, one small picture of the task's window goes to Qwen.");
    setText(this.cloudIdleHint, gpt
      ? "While no task runs, send OpenAI up to 1 frame per second of your whole screen."
      : "With each sentence you say while no task runs, one picture of your whole screen goes to Qwen.");
    const cloud = cloudLine(state);
    setText(this.cloudNote, cloud);
    setAttr(this.cloudNote, "data-on", String(on));
    setShown(this.cloudNote, cloud !== "");
  }

  private updateInput(state: OverlayState): void {
    const takes = TAKES_REQUEST.includes(state.phase);
    const steers = takesSteering(state);
    // What was typed went out as the request: clear it once the task runs.
    if (TAKES_REQUEST.includes(this.phase) && !takes) this.input.value = "";
    this.updateSteering(state);
    const cloud = blocksDictation(state.liveVoice);
    const voice = this.voice.available && !cloud;
    const listening = state.liveVoice.provider !== "gpt-live" ? "Speak or type. Speak over a reply to interrupt."
      : state.liveVoice.connected ? "Talk to GPT-Live. Type to control the desktop." : "Wait for GPT-Live to connect";
    const waiting = state.liveVoice.opening === "gpt-live" ? "Wait for GPT-Live to connect or type" : "Wait for the microphone or type";
    setAttr(this.input, "placeholder", cloud ? (state.liveVoice.listening ? listening : waiting) : placeholder(state, voice));
    const typing = takes || steers;
    if (this.input.disabled === typing) this.input.disabled = !typing;
    if (this.run.disabled === typing) this.run.disabled = !typing;
    setText(this.run, steers ? "Change" : "Run");
    if (this.mic.disabled === voice) this.mic.disabled = !voice;
    setAttr(this.mic, "title", cloud ? "Turn off Cloud voice to use local dictation" : voice ? null : (this.voice.reason ?? VOICE_UNAVAILABLE));
    setAttr(this.mic, "aria-pressed", String(voice && state.micOn));
    this.updateCloudVoice(state);
    // Listening that stopped on its own says why, where the person is looking; so does a spoken task held back
    // because it is short.
    const note = this.voice.stopped ?? this.voice.held ?? null;
    setText(this.voiceNote, note ?? "");
    setShown(this.voiceNote, takes && note !== null);
    for (const [mode, button] of this.modes) setAttr(button, "aria-pressed", String(mode === state.mode));
    setText(this.modeHint, MODES.find((m) => m.mode === state.mode)?.hint ?? "");
    setShown(this.modesRow, takes);
    if (state.draft !== this.shownDraft) {
      this.input.value = state.draft;
      this.shownDraft = state.draft;
    }
  }

  /** A new instruction typed while the task works: sent from the input, and its words back if it was not taken. */
  private updateSteering(state: OverlayState): void {
    const { steering } = state;
    if (steering !== this.shownSteering && steering !== null) {
      if (steering.state === "sending") this.input.value = "";
      const givenBack = steering.state === "not_taken" || steering.state === "ended";
      // After anything typed since, never in its place: the note says the words are back in the box.
      if (givenBack) this.input.value = this.input.value === "" ? steering.text : `${this.input.value} ${steering.text}`;
    }
    this.shownSteering = steering;
    const note = steerNote(state);
    setText(this.steerNote, note);
    setShown(this.steerNote, note !== "");
  }

  private updateTurns(state: OverlayState): void {
    setShown(this.turns, state.turns.length > 0);
    if (state.turns.length !== this.shownTurns) {
      this.shownTurns = state.turns.length;
      this.turns.replaceChildren(
        ...state.turns.map((turn, i) => {
          const more = el("button", { type: "button", class: "turn-more", "data-part": "turn-more", "aria-expanded": "false" }, [
            "Show all",
          ]);
          more.addEventListener("click", () => {
            if (this.unfolded.has(i)) this.unfolded.delete(i);
            else this.unfolded.add(i);
            if (this.last !== null) this.foldTurns(this.last);
            this.seenParts.relook();
          });
          this.more[i] = more;
          return el("li", {}, [
            el("span", { class: "turn-request", "data-part": "turn-request" }, [turn.request]),
            el("span", { class: "turn-summary" }, [turn.summary]),
          ]);
        }),
      );
      this.more.length = state.turns.length;
    }
    this.foldTurns(state);
  }

  /**
   * While a question is open, each request in the history is folded to two lines, so the question below stays near
   * the top; a "Show all" under a request that does not fit unfolds it. The question itself is never folded.
   */
  private foldTurns(state: OverlayState): void {
    const asking = state.phase === "confirm" && state.confirm !== null;
    const id = asking ? (state.confirm?.id ?? "") : "";
    if (id !== this.unfoldedFor) {
      this.unfolded.clear();
      this.unfoldedFor = id;
    }
    let measure = false;
    [...this.turns.children].forEach((row, i) => {
      const request = row.querySelector<HTMLElement>(".turn-request");
      const more = this.more[i];
      if (request === null || more === undefined) return;
      const open = this.unfolded.has(i);
      const folded = asking && !open;
      if (folded && request.getAttribute("data-folded") === null) measure = true;
      setAttr(request, "data-folded", folded ? "true" : null);
      setAttr(more, "aria-expanded", String(open));
      setText(more, open ? "Show less" : "Show all");
      // In the page only while it has something to unfold, so the row reads as it did when there is nothing to fold.
      if (asking && (open || request.getAttribute("data-overflows") === "true")) {
        if (more.parentNode !== row) request.after(more);
      } else if (more.parentNode !== null) more.remove();
    });
    if (measure) this.seeing.later(() => this.measureFolds());
  }

  /** Marks which folded requests are cut off, once laid out, so only those offer "Show all". */
  private measureFolds(): void {
    for (const request of this.turns.querySelectorAll<HTMLElement>(".turn-request[data-folded]")) {
      setAttr(request, "data-overflows", request.scrollHeight > request.clientHeight + 1 ? "true" : null);
    }
    if (this.last !== null) this.foldTurns(this.last);
  }

  private updateNow(state: OverlayState, labels: KeyLabels): void {
    const shown = state.phase !== "prompt" && state.request !== "";
    setShown(this.now, shown);
    if (!shown) return;
    const running = isRunning(state.phase);
    setText(this.request, state.request);
    setText(this.elapsed, elapsed(state.elapsedMs));
    const sharing = sharingLabel(state);
    setText(this.sharing, sharing);
    setShown(this.sharing, sharing !== "");
    this.nowButtons.update(running ? (state.phase === "paused" ? [STOP] : [PAUSE, STOP]) : [], labels);
    this.updateSteps(state, running);
    this.updateAsk(state, labels);
    this.updateResult(state, labels);
  }

  /**
   * Rows are added as steps come; earlier rows are kept, never drawn again. A new instruction the agent read shows
   * among them, after the steps that came before it.
   */
  private updateSteps(state: OverlayState, running: boolean): void {
    const rows = this.steps.children;
    const lines = stepLines(state);
    while (rows.length > lines.length) rows[rows.length - 1]?.remove();
    lines.forEach((line, i) => {
      let row = rows[i];
      if (row === undefined) {
        row = el("li");
        this.steps.append(row);
      }
      setText(row, line.title);
      const current = running && line.step === state.steps.length - 1 && state.phase === "working";
      setAttr(row, "data-state", current ? "current" : "done");
      setAttr(row, "aria-current", current ? "step" : null);
      setAttr(row, "data-dry", line.dry ? "true" : null);
      setAttr(row, "data-kind", line.step === null ? "instruction" : null);
    });
    setShown(this.steps, lines.length > 0);
    this.foldSteps(state);
  }

  /**
   * While a question is open, the steps are folded to the last one, so the question opens near the top of the panel
   * instead of under them; "Show all N steps" unfolds them. Nothing is scrolled, and what counts as seen is unchanged.
   */
  private foldSteps(state: OverlayState): void {
    const id = state.phase === "confirm" ? (state.confirm?.id ?? "") : "";
    const rows = [...this.steps.children] as HTMLElement[];
    const foldable = id !== "" && rows.length > 1;
    const open = foldable && this.stepsUnfoldedFor === id;
    rows.forEach((row, i) => setShown(row, !foldable || open || i === rows.length - 1));
    setShown(this.stepsMore, foldable);
    setText(this.stepsMore, open ? "Show less" : `Show all ${rows.length} steps`);
    setAttr(this.stepsMore, "aria-expanded", String(open));
  }

  private updateAsk(state: OverlayState, labels: KeyLabels): void {
    let text = "";
    let buttons: ButtonSpec[] = [];
    if (state.phase === "confirm") {
      text = state.confirm?.question ?? "";
      buttons = answerButtons(state);
    } else if (state.phase === "paused") {
      text = state.message;
      buttons = state.resumable ? [RESUME] : [];
    } else if (state.phase === "guiding") {
      text = [state.guide?.title ?? "", guideMeta(state)].filter((part) => part !== "").join(" · ");
      buttons = [guideButton(state)];
    }
    setShown(this.ask, text !== "");
    setText(this.question, text);
    this.updateConfirmParts(state);
    this.askButtons.update(buttons, labels);
    this.updateScrollHint();
  }

  /**
   * While Allow is withheld only because parts of a picture question have not been in view, says to scroll and
   * offers "Show the rest"; never while Allow is offered, for a question without a picture, before the parts were
   * first looked for, or on a page that cannot be seen.
   */
  private updateScrollHint(): void {
    const state = this.last;
    const confirm = state?.phase === "confirm" ? state.confirm : null;
    const withheld =
      state !== null &&
      confirm !== null &&
      confirm.picture === "shown" &&
      this.askPreview.image !== null &&
      !canAllow(state) &&
      partsToSee(confirm).some((part) => !confirm.seen.includes(part));
    // Not while every part not yet seen is in view and only waiting out SEEN_AFTER_MS: there is nothing to scroll to.
    const shown =
      withheld && this.seenParts.hasLooked(confirm.id) && this.seeing.hidden?.() !== true && !this.seenParts.onlyWaiting();
    // Nothing about scrolling is left to read once Allow is offered or the question has gone.
    if (!withheld || confirm.id !== this.scrollHintSaidFor) {
      setText(this.scrollHintSaid, "");
      this.scrollHintSaidFor = withheld ? confirm.id : "";
      this.showRestFocusLentFor = "";
    }
    if (!shown) {
      if (this.scrollHint.parentNode !== null) {
        const focused = this.scrollHint.contains(this.node.ownerDocument.activeElement);
        this.scrollHint.remove();
        // Not left on the page, and not moved to an answer button: a second Enter must not answer. preventScroll, as
        // a scroll would change what is in view.
        if (focused) this.question.focus({ preventScroll: true });
        this.showRestFocusLentFor = focused && withheld ? confirm.id : "";
      }
      return;
    }
    const delta = this.towardUnseen();
    const words = scrollHint(confirm.allow || "Allow", delta < 0 ? "up" : delta > 0 ? "down" : "");
    setText(this.scrollHintText, words);
    setText(this.scrollHintSaid, words);
    if (this.scrollHint.parentNode !== this.askFoot) {
      this.askFoot.insertBefore(this.scrollHint, this.askButtons.node);
      if (this.showRestFocusLentFor === confirm.id && this.node.ownerDocument.activeElement === this.question) {
        this.showRest.focus({ preventScroll: true });
      }
      this.showRestFocusLentFor = "";
    }
    // Disabled only when nothing can be scrolled towards a part not yet seen.
    if (this.showRest.disabled !== (delta === 0)) this.showRest.disabled = delta === 0;
  }

  private towardUnseen(): number {
    const { scrollTop, scrollHeight, clientHeight } = this.body;
    return this.seenParts.towardUnseen({ up: scrollTop, down: Math.max(0, scrollHeight - clientHeight - scrollTop) }, PAGE_OVERLAP);
  }

  /**
   * Scrolls the panel body towards the first part not yet seen, up or down, one visible page at most. What counts as
   * seen is still only what the visibility check finds in view after the scroll.
   */
  private showUnseen(): void {
    this.body.scrollTop += this.towardUnseen();
  }

  /** The parts only a question has: who asks, its picture, the text in the area and the assistant's words. */
  private updateConfirmParts(state: OverlayState): void {
    const confirm = state.phase === "confirm" ? state.confirm : null;
    this.questionBlock.labelShown(confirm !== null);
    setAttr(this.ask, "data-picture", confirm === null || confirm.picture === "none" ? null : confirm.picture);
    this.askPreview.update(confirmPreview(state), confirm?.id ?? "");
    setShown(this.pictureMissing, confirm?.picture === "missing");
    const lines = confirm?.screenText ?? [];
    const list = this.screenText.body;
    if (JSON.stringify(lines) !== JSON.stringify([...list.children].map((item) => item.textContent))) {
      // textContent only: what was read from a window is shown as it is, never taken as markup.
      list.replaceChildren(
        ...lines.map((line) => {
          const item = el("li");
          item.textContent = line;
          return item;
        }),
      );
    }
    setShown(this.screenText.node, lines.length > 0);
    const target = confirm?.target ?? null;
    setText(this.target.body, target === null ? "" : `\u201c${target}\u201d`);
    setShown(this.target.node, target !== null);
    this.watchSeen(state);
  }

  /** Once its picture is drawn, watches for the parts of a picture question the person has not yet had in view. */
  private watchSeen(state: OverlayState): void {
    const confirm = state.phase === "confirm" ? state.confirm : null;
    const image = this.askPreview.image;
    if (confirm === null || confirm.picture !== "shown" || image === null) return this.seenParts.forget();
    const nodes: Record<AskPart, HTMLElement> = { picture: image, question: this.question, screenText: this.screenText.node };
    const unseen = partsToSee(confirm).filter((part) => !confirm.seen.includes(part));
    this.seenParts.watch(confirm.id, unseen.map((part) => [part, nodes[part]]));
  }

  private updateResult(state: OverlayState, labels: KeyLabels): void {
    const finished = state.phase === "done" || state.phase === "failed" || state.phase === "undone";
    setShown(this.result, finished);
    setText(this.answer, finished ? state.message : "");
    setText(this.detail, state.phase === "failed" ? state.detail : "");
    setShown(this.detail, state.phase === "failed" && state.detail !== "");
    this.resultButtons.update(state.phase === "failed" ? [RETRY, DISMISS] : state.phase === "done" ? [DISMISS] : [], labels);
  }
}

/**
 * Draws the overlay for a state. All behaviour lives in the reducer; this only shows it. `keys` is read on every draw;
 * `voice` says whether speech recognition works here, read on every draw: without it the mic is greyed out, its
 * tooltip says why, and listening that stopped on its own says so under the input. `true` or `false` is a fixed answer.
 */
export function createView(
  root: HTMLElement,
  emit: Emit,
  keys: () => KeyLabels,
  voice: boolean | VoiceInfo,
  seeing: Seeing = PAGE_SEEING,
): Show {
  const info: VoiceInfo = typeof voice === "boolean" ? { available: voice } : voice;
  let pill: Pill | null = null;
  let panel: Panel | null = null;
  let focused = false;

  return (state) => {
    if (root.dataset["phase"] !== state.phase) root.dataset["phase"] = state.phase;
    if (state.phase === "idle") {
      if (root.firstChild !== null) root.replaceChildren();
      panel?.dropPreview();
      panel?.resetCloudPermissions();
      focused = false;
      return;
    }
    if (state.phase === "prompt" || state.view === "panel") {
      panel ??= new Panel(emit, info, seeing);
      if (root.firstChild !== panel.node) root.replaceChildren(panel.node);
      panel.update(state, keys());
      if (state.focused && !focused) panel.focus();
    } else {
      pill ??= new Pill(emit);
      if (root.firstChild !== pill.node) root.replaceChildren(pill.node);
      pill.update(state, keys());
      panel?.dropPreview();
      if (state.sharing.kind !== "all") panel?.resetCloudPermissions();
    }
    focused = state.focused;
  };
}
