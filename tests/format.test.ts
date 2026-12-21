import { describe, expect, it } from "vitest";
import { elapsed, stepMeta } from "../src/core/format";

describe("elapsed", () => {
  it.each([
    [0, "0:00"],
    [7_000, "0:07"],
    [7_999, "0:07"],
    [65_000, "1:05"],
    [3_600_000, "60:00"],
  ])("formats %i ms as %s", (ms, text) => {
    expect(elapsed(ms)).toBe(text);
  });

  it("treats a negative duration as zero", () => {
    expect(elapsed(-5)).toBe("0:00");
  });
});

describe("stepMeta", () => {
  it("joins the step number and the elapsed time", () => {
    expect(stepMeta(2, 3_000)).toBe("step 2 · 0:03");
  });
});
