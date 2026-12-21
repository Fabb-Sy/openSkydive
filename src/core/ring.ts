import type { GuideMark, OverlayState } from "./overlayState";

/** What the overlay wants on screen besides the bar. */
export interface Marks {
  /** Whether the full-screen ink is needed. Only a guide mark needs it, so it is down while the agent acts. */
  ink: boolean;
}

export function shownGuide(state: OverlayState): GuideMark | null {
  return state.phase === "guiding" && state.guide !== null && state.guide.shape !== "none" ? state.guide : null;
}

export function marksFor(state: OverlayState): Marks {
  return { ink: shownGuide(state) !== null };
}
