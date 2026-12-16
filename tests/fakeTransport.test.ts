import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { isPreviewDataUrl, type AgentEvent } from "../src/core/protocol";
import { FakeTransport } from "../src/transport/fakeTransport";

describe("FakeTransport", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  const listen = (transport: FakeTransport): AgentEvent[] => {
    const seen: AgentEvent[] = [];
    transport.onEvent((event) => seen.push(event));
    return seen;
  };

  it("thinks, steps and finishes after a start in Act mode", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "Export", mode: "act" });
    vi.runAllTimers();
    const types = seen.map((e) => e.type);
    expect(types[0]).toBe("thinking");
    expect(types.filter((t) => t === "step")).toHaveLength(4);
    expect(types.at(-1)).toBe("done");
  });

  it("stamps every event with the task it was started for", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t9", text: "Export", mode: "act" });
    vi.runAllTimers();
    expect(new Set(seen.map((e) => e.task))).toEqual(new Set(["t9"]));
  });

  it("marks every step as dry in Dry run mode", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "Export", mode: "dry" });
    vi.runAllTimers();
    const steps = seen.filter((e) => e.type === "step");
    expect(steps.every((e) => e.type === "step" && e.dry)).toBe(true);
  });

  it("points instead of stepping in Guide mode", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "How do I export?", mode: "guide" });
    vi.runAllTimers();
    const types = seen.map((e) => e.type);
    expect(types).toContain("guide");
    expect(types).not.toContain("step");
  });

  it("follows up in the mode it was last told", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "set_mode", mode: "guide" });
    transport.send({ type: "follow_up", task: "t1", text: "How?" });
    vi.runAllTimers();
    expect(seen.map((e) => e.type)).toContain("guide");
  });

  it("asks before sending when the request mentions sending", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "Reply and send it", mode: "act" });
    vi.runAllTimers();
    expect(seen.at(-1)?.type).toBe("confirm");
  });

  it("asks with a picture of the area when the request is about an area", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "Click in this area when it turns green", mode: "act" });
    vi.runAllTimers();
    const asked = seen.at(-1);
    expect(asked?.type).toBe("confirm");
    expect(asked?.type === "confirm" && isPreviewDataUrl(asked.preview)).toBe(true);
  });

  it("finishes once the confirmation is allowed", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "Reply and send it", mode: "act" });
    vi.runAllTimers();
    transport.send({ type: "answer", task: "t1", id: "c1", allow: true });
    vi.runAllTimers();
    expect(seen.at(-1)?.type).toBe("done");
  });

  it("emits nothing more after stop, except that it stopped", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "Export", mode: "act" });
    vi.advanceTimersByTime(100);
    transport.send({ type: "stop", task: "t1" });
    const count = seen.length;
    vi.runAllTimers();
    expect(seen.slice(count - 1).map((e) => e.type)).toEqual(["stopped"]);
  });

  it("holds its script while paused and continues after resume", () => {
    const transport = new FakeTransport();
    const seen = listen(transport);
    transport.send({ type: "start", task: "t1", text: "Export", mode: "act" });
    transport.send({ type: "pause", task: "t1" });
    vi.runAllTimers();
    expect(seen.at(-1)?.type).toBe("paused");
    transport.send({ type: "resume", task: "t1" });
    vi.runAllTimers();
    expect(seen.at(-1)?.type).toBe("done");
  });

  it("stops delivering to a listener that unsubscribed", () => {
    const transport = new FakeTransport();
    const seen: AgentEvent[] = [];
    const off = transport.onEvent((event) => seen.push(event));
    off();
    transport.send({ type: "start", task: "t1", text: "Export", mode: "act" });
    vi.runAllTimers();
    expect(seen).toEqual([]);
  });
});
