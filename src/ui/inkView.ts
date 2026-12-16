import type { GuideMark, OverlayState, Phase } from "../core/overlayState";
import { el } from "./dom";

type Ring = "blue" | "amber" | "none";

const ARROW_GAP = 6; // between the mark and the arrow's tip
const ARROW = { w: 36, h: 56 };
const LABEL_GAP = 4; // between the arrow's tail and the label
const LABEL_ROOM = 48; // the height a label needs under its arrow; with less, both go above the mark
const AMBER: readonly Phase[] = ["paused", "confirm", "undone"];

function ringFor(state: OverlayState): Ring {
  if (AMBER.includes(state.phase)) return "amber";
  if (state.phase === "working") return "blue";
  // While it works out the next step too, from the moment the task is sent; a guide leaves the clicking to you.
  if (state.phase === "thinking" && state.mode !== "guide") return "blue";
  return "none";
}

function shownGuide(state: OverlayState): GuideMark | null {
  return state.phase === "guiding" && state.guide !== null && state.guide.shape !== "none" ? state.guide : null;
}

/** The ring, an arrow pointing at it with the label at its tail, and a spotlight that dims the rest after a while. */
function guideMarks(guide: GuideMark): HTMLElement[] {
  const box = { left: `${guide.x}px`, top: `${guide.y}px`, width: `${guide.w}px`, height: `${guide.h}px` };
  const spot = el("div", { class: "ink-spot", "data-part": "ink-spot", "data-shape": guide.shape });
  const mark = el("div", { class: "ink", "data-part": "ink", "data-shape": guide.shape });
  Object.assign(spot.style, box);
  Object.assign(mark.style, box);
  const below = guide.y + guide.h + ARROW_GAP;
  const fitsBelow = below + ARROW.h + LABEL_GAP + LABEL_ROOM <= window.innerHeight;
  const arrow = el("div", { class: "ink-arrow", "data-part": "ink-arrow", "data-side": fitsBelow ? "below" : "above" });
  const label = el("div", { class: "glass ink-label", "data-part": "ink-label" }, [guide.label]);
  const above = window.innerHeight - guide.y + ARROW_GAP;
  Object.assign(arrow.style, {
    left: `${guide.x + guide.w / 2 - ARROW.w / 2}px`,
    width: `${ARROW.w}px`,
    height: `${ARROW.h}px`,
    ...(fitsBelow ? { top: `${below}px` } : { bottom: `${above}px` }),
  });
  const labelAt = (fitsBelow ? below : above) + ARROW.h + LABEL_GAP;
  Object.assign(label.style, { left: `${guide.x}px`, ...(fitsBelow ? { top: `${labelAt}px` } : { bottom: `${labelAt}px` }) });
  return [spot, mark, arrow, label];
}

/** Draws on the whole screen, never takes the mouse: the ring while the agent acts, and guide marks. */
export function createInkView(root: HTMLElement): (state: OverlayState) => void {
  let drawn = "";
  return (state) => {
    root.dataset["ring"] = ringFor(state);
    root.dataset["dry"] = String(state.step?.dry === true);
    const guide = shownGuide(state);
    // Redrawing restarts the CSS delay before the spotlight; states arrive as new JSON objects, so compare values.
    const key = guide === null ? "" : JSON.stringify(guide);
    if (key === drawn) return;
    drawn = key;
    root.replaceChildren(...(guide === null ? [] : guideMarks(guide)));
  };
}
