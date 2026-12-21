import { describe, expect, it } from "vitest";
import { initialState, reduce, type OverlayInput, type OverlayState } from "../src/core/overlayState";
import { windowEffects } from "../src/core/windowEffects";

const after = (from: OverlayState, inputs: OverlayInput[]): OverlayState => inputs.reduce(reduce, from);
const idle = initialState();
const prompt = after(idle, [{ type: "ui/open" }]);
const thinking = after(prompt, [{ type: "ui/submit", task: "t1", text: "Export this report", at: 0 }]);
const working = after(thinking, [{ type: "step", task: "t1", n: 1, title: "Clicking Export", dry: false }]);
const done = after(working, [{ type: "done", task: "t1", summary: "Saved it", steps: 3 }]);
/** A task shown in the panel, as chosen in Settings, while the keyboard stays with the app you were in. */
const panelWorking = after(initialState({ defaultView: "panel" }), [
  { type: "ui/open" },
  { type: "ui/submit", task: "t1", text: "Export this report", at: 0 },
  { type: "step", task: "t1", n: 1, title: "Clicking Export", dry: false },
]);
const types = (prev: OverlayState, next: OverlayState): string[] => windowEffects(prev, next).map((e) => e.type);

describe("windowEffects", () => {
  it("shows the bar and takes the keyboard when the prompt opens", () => {
    expect(types(idle, prompt)).toEqual(["show", "takeFocus"]);
  });

  it("hands the keyboard back to the app you were in once a task starts", () => {
    expect(types(prompt, thinking)).toContain("returnFocus");
  });

  it("starts listening for Esc twice once a task runs", () => {
    expect(windowEffects(prompt, thinking)).toContainEqual({ type: "escape", on: true });
  });

  it("stops listening for Esc when the task ends", () => {
    expect(windowEffects(working, done)).toContainEqual({ type: "escape", on: false });
  });

  it("does nothing between two running phases", () => {
    expect(windowEffects(thinking, working)).toEqual([]);
  });

  it("hides the bar and gives the keyboard back when the prompt closes", () => {
    expect(types(prompt, idle)).toEqual(["hide", "returnFocus"]);
  });

  it("gives the keyboard back after a question is answered in the bar", () => {
    const asked = after(working, [{ type: "confirm", task: "t1", id: "c", question: "Send?", allow: "Send" }]);
    const answered = after(asked, [{ type: "ui/answer", allow: true }]);
    expect(types(asked, answered)).toContain("returnFocus");
  });

  it("gives the keyboard back when the agent resumes", () => {
    const paused = after(working, [{ type: "paused", task: "t1", reason: "r", resumable: true }]);
    const resumed = after(paused, [{ type: "resumed", task: "t1" }]);
    expect(types(paused, resumed)).toContain("returnFocus");
  });

  it("gives the keyboard back when a task is stopped from the bar", () => {
    expect(types(working, after(working, [{ type: "ui/stop" }]))).toContain("returnFocus");
  });

  it("ends tasks without sending task details to the shell", () => {
    const failed = after(working, [{ type: "failed", task: "t1", reason: "Couldn't find it", detail: "" }]);
    expect(windowEffects(working, done)).toEqual([{ type: "escape", on: false }]);
    expect(windowEffects(working, failed)).toEqual([{ type: "escape", on: false }]);
    expect(types(working, after(working, [{ type: "ui/stop" }]))).toEqual(["escape", "hide", "returnFocus"]);
  });

  it("hides the bar and returns focus on dismissal to idle", () => {
    const dismissed = after(done, [{ type: "ui/dismiss" }]);
    expect(types(done, dismissed)).toEqual(["hide", "returnFocus"]);
  });

  it("shows the bar without taking the keyboard when a task starts from elsewhere", () => {
    const external = after(idle, [{ type: "ui/open" }, { type: "ui/submit", task: "t1", text: "x", at: 0 }]);
    expect(types(idle, external)).toEqual(["show", "escape"]);
  });

  it("does nothing when nothing changed", () => {
    expect(windowEffects(working, working)).toEqual([]);
  });

  describe("the panel", () => {
    it("takes the keyboard when opened over a running task", () => {
      expect(types(working, reduce(working, { type: "ui/open" }))).toEqual(["takeFocus"]);
    });

    it("gives the keyboard back when it collapses to the pill", () => {
      const panel = reduce(working, { type: "ui/open" });
      expect(types(panel, reduce(panel, { type: "ui/close" }))).toEqual(["returnFocus"]);
    });

    it("gives the keyboard back once a follow-up is sent", () => {
      const open = reduce(done, { type: "ui/open" });
      const sent = reduce(open, { type: "ui/submit", task: "t2", text: "Now email it", at: 1 });
      expect(types(open, sent).filter((t) => t === "returnFocus")).toEqual(["returnFocus"]);
    });

    it("is never taken by the agent's own progress", () => {
      const next = reduce(panelWorking, { type: "step", task: "t1", n: 2, title: "Typing", dry: false });
      expect(types(panelWorking, next)).toEqual([]);
    });
  });

  describe("in mascot style, where the bee shows the work", () => {
    const quiet = { quiet: true };

    it("hides the bar while the agent thinks or acts", () => {
      expect(windowEffects(prompt, thinking, quiet).map((e) => e.type)).toContain("hide");
    });

    it("shows the bar again when it needs you", () => {
      const asked = after(working, [{ type: "confirm", task: "t1", id: "c", question: "Send?", allow: "Send" }]);
      expect(windowEffects(working, asked, quiet).map((e) => e.type)).toContain("show");
    });

    it("shows the bar with the result", () => {
      expect(windowEffects(working, done, quiet).map((e) => e.type)).toContain("show");
    });

    it("keeps the panel on screen when you opened it", () => {
      const next = reduce(panelWorking, { type: "step", task: "t1", n: 2, title: "x", dry: false });
      expect(windowEffects(panelWorking, next, quiet).map((e) => e.type)).not.toContain("hide");
    });

    it("does nothing between steps", () => {
      expect(windowEffects(thinking, working, quiet)).toEqual([]);
    });
  });
});
