import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { EVENT_TYPES, isPreviewDataUrl, parseEvent, PREVIEW_MAX_LENGTH, serializeCommand } from "../src/core/protocol";

const fixtures = readFileSync(resolve(__dirname, "../protocol/fixtures.jsonl"), "utf8")
  .split("\n")
  .filter((line) => line.trim() !== "")
  .map((line) => ({ line, json: JSON.parse(line) as { dir: string; type: string } }));

describe("parseEvent", () => {
  const events = fixtures.filter((f) => f.json.dir === "event");

  it.each(events)("parses the $json.type fixture", ({ line, json }) => {
    expect(parseEvent(line)?.type).toBe(json.type);
  });

  it("covers every event type with a fixture", () => {
    expect(new Set(events.map((e) => e.json.type))).toEqual(new Set(EVENT_TYPES));
  });

  it("returns null for a line that is not JSON", () => {
    expect(parseEvent("Traceback (most recent call last):")).toBeNull();
  });

  it("returns null for an unknown event type", () => {
    expect(parseEvent('{"dir":"event","type":"teleport","task":"t1"}')).toBeNull();
  });

  it("returns null for a command line", () => {
    expect(parseEvent('{"dir":"command","type":"stop","task":"t1"}')).toBeNull();
  });

  it("returns null when a required field is missing", () => {
    expect(parseEvent('{"dir":"event","type":"step","task":"t1","n":1}')).toBeNull();
  });
});

describe("a confirm's preview", () => {
  const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
  const JPEG = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQ==";
  const confirm = (preview: unknown): string =>
    JSON.stringify({ dir: "event", type: "confirm", task: "t1", id: "c1", question: "Allow clicks here?", allow: "Allow", preview });

  it.each([
    ["a PNG", PNG],
    ["a JPEG", JPEG],
    ["one at the length limit", `data:image/png;base64,${"A".repeat(PREVIEW_MAX_LENGTH - "data:image/png;base64,".length)}`],
  ])("keeps %s", (_name, preview) => {
    expect(isPreviewDataUrl(preview)).toBe(true);
    expect(parseEvent(confirm(preview))).toEqual({
      type: "confirm",
      task: "t1",
      id: "c1",
      question: "Allow clicks here?",
      allow: "Allow",
      preview,
    });
  });

  it.each([
    ["a wrong prefix", "data:image/gif;base64,R0lGODlhAQABAAAAACw="],
    ["a prefix in other case", "DATA:image/png;base64,iVBORw0KGgo="],
    ["a javascript: URL", "javascript:alert(1)"],
    ["a remote URL", "https://example.com/a.png"],
    ["an SVG", "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="],
    ["characters that are not base64", 'data:image/png;base64,iVBOR"onerror="alert(1)'],
    ["a line break in the data", "data:image/png;base64,iVBOR\nw0KGgo="],
    ["no data at all", "data:image/png;base64,"],
    ["one over the length limit", `data:image/png;base64,${"A".repeat(PREVIEW_MAX_LENGTH - "data:image/png;base64,".length + 1)}`],
    ["a number", 42],
    ["an object", { src: PNG }],
    ["null", null],
  ])("drops %s and still shows the question", (_name, preview) => {
    expect(isPreviewDataUrl(preview)).toBe(false);
    const event = parseEvent(confirm(preview));
    expect(event).toEqual({ type: "confirm", task: "t1", id: "c1", question: "Allow clicks here?", allow: "Allow" });
    expect(event).not.toHaveProperty("preview");
  });

  it("is not taken from any other event", () => {
    const line = JSON.stringify({ dir: "event", type: "thinking", task: "t1", preview: PNG });
    expect(parseEvent(line)).toEqual({ type: "thinking", task: "t1" });
  });
});

describe("serializeCommand", () => {
  const commands = fixtures.filter((f) => f.json.dir === "command");

  it.each(commands)("round-trips the $json.type fixture", ({ json }) => {
    const { dir: _dir, ...command } = json as Record<string, unknown> & { dir: string };
    expect(JSON.parse(serializeCommand(command as never))).toEqual(json);
  });
});
