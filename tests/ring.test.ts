import { describe, expect, it } from "vitest";
import { initialState, reduce, type OverlayInput, type OverlayState } from "../src/core/overlayState";
import { marksFor } from "../src/core/ring";

const state = (inputs: OverlayInput[]): OverlayState => inputs.reduce(reduce, initialState());
const started = (mode: "act" | "guide" = "act"): OverlayInput[] => [
  { type: "ui/open" },
  { type: "ui/setMode", mode },
  { type: "ui/submit", task: "t1", text: "Export this report", at: 0 },
];
const step = (dry: boolean): OverlayInput => ({ type: "step", task: "t1", n: 1, title: "Clicking Export", dry });
const mark: OverlayInput = {
  type: "guide", task: "t1", n: 1, total: 1, title: "Click Export", shape: "circle", x: 1088, y: 295, w: 116, h: 56, label: "1 · Click here",
};

describe("the full-screen ink", () => {
  it("is down while the agent acts, so nothing covers the whole screen then", () => {
    expect(marksFor(state([...started(), step(false)]))).toEqual({ ink: false });
  });

  it("is up while a guide shows a mark", () => {
    expect(marksFor(state([...started("guide"), mark]))).toEqual({ ink: true });
  });

  it("is down while idle", () => {
    expect(marksFor(initialState())).toEqual({ ink: false });
  });

  it("is down for a guide step with no mark to draw", () => {
    expect(marksFor(state([...started("guide"), { ...mark, shape: "none" } as OverlayInput])).ink).toBe(false);
  });
});
