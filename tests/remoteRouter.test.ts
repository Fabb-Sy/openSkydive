import { describe, expect, it } from "vitest";
import { initialState, reduce, type OverlayInput, type OverlayState } from "../src/core/overlayState";
import { routeRemote } from "../src/core/remoteRouter";

const state = (inputs: OverlayInput[]): OverlayState => inputs.reduce(reduce, initialState());
const running = state([{ type: "ui/open" }, { type: "ui/submit", task: "t1", text: "x", at: 0 }]);
const done = reduce(running, { type: "done", task: "t1", summary: "ok", steps: 0 });

describe("routeRemote", () => {
  it("starts a fresh task in the asked mode when nothing runs", () => {
    expect(routeRemote({ type: "run_task", text: "Export it", mode: "dry" }, initialState())).toEqual([
      { type: "dismiss" },
      { type: "setMode", mode: "dry" },
      { type: "open" },
      { type: "submit", text: "Export it" },
    ]);
  });

  it("starts fresh even when a finished task is still on screen", () => {
    expect(routeRemote({ type: "run_task", text: "x", mode: "act" }, done)[0]).toEqual({ type: "dismiss" });
  });

  it("starts a task the calling agent drives, the same way", () => {
    expect(routeRemote({ type: "drive", text: "Mail it to Dana", mode: "act" }, done)).toEqual([
      { type: "dismiss" },
      { type: "setMode", mode: "act" },
      { type: "open" },
      { type: "drive", text: "Mail it to Dana" },
    ]);
    expect(routeRemote({ type: "drive", text: "x", mode: "act" }, running)).toEqual([]);
  });

  it("does not interrupt a running task", () => {
    expect(routeRemote({ type: "run_task", text: "x", mode: "act" }, running)).toEqual([]);
  });

  it("carries a waiting request's id to the start, and turns it down while a task runs", () => {
    expect(routeRemote({ type: "run_task", text: "Export it", mode: "act", request: "q1" }, done).at(-1)).toEqual({
      type: "submit", text: "Export it", remote: "q1",
    });
    expect(routeRemote({ type: "drive", text: "Mail it", mode: "act", request: "q2" }, initialState()).at(-1)).toEqual({
      type: "drive", text: "Mail it", remote: "q2",
    });
    expect(routeRemote({ type: "run_task", text: "x", mode: "act", request: "q3" }, running)).toEqual([
      { type: "declineRemote", request: "q3" },
    ]);
    expect(routeRemote({ type: "drive", text: "x", mode: "act", request: "q4" }, running)).toEqual([
      { type: "declineRemote", request: "q4" },
    ]);
  });

  it("stops", () => {
    expect(routeRemote({ type: "stop" }, running)).toEqual([{ type: "stop" }]);
  });

  it("changes mode", () => {
    expect(routeRemote({ type: "set_mode", mode: "guide" }, initialState())).toEqual([{ type: "setMode", mode: "guide" }]);
  });

  it("ignores a request it does not know", () => {
    expect(routeRemote({ type: "teleport" } as never, initialState())).toEqual([]);
  });
});

describe("cloud voice and remote requests", () => {
  it("no remote request turns cloud voice on", () => {
    const request = { type: "set_live_voice", on: true } as unknown as Parameters<typeof routeRemote>[0];
    expect(routeRemote(request, initialState())).toEqual([]);
  });
});
