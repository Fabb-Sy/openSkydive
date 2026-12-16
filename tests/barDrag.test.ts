import { beforeEach, describe, expect, it } from "vitest";
import { attachBarDrag } from "../src/ui/barDrag";

type Call = [string, Record<string, unknown> | undefined];

let root: HTMLElement;
let empty: HTMLElement;
let stop: HTMLButtonElement;
let calls: Call[];
let frames: (() => void)[];
let movable: boolean;
const nextFrame = (): void => frames.splice(0).forEach((run) => run());
const pointer = (target: Element, type: string, screenX: number, screenY: number): void => {
  target.dispatchEvent(new PointerEvent(type, { bubbles: true, button: 0, pointerId: 1, screenX, screenY }));
};
const names = (): string[] => calls.map(([name]) => name);

beforeEach(() => {
  document.body.innerHTML = '<div id="root"><div class="pill"><span class="title">Working</span><button>Stop</button></div></div>';
  root = document.getElementById("root") as HTMLElement;
  empty = root.querySelector(".title") as HTMLElement;
  stop = root.querySelector("button") as HTMLButtonElement;
  calls = [];
  frames = [];
  movable = true;
  attachBarDrag(
    root,
    { invoke: async (command, args) => void calls.push([command, args]) },
    () => movable,
    (run) => frames.push(run),
  );
});

describe("dragging the bar", () => {
  it("begins a drag once the pointer moves, and moves the bar by its offset", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 130, 110);
    expect(names()).toEqual(["begin_bar_drag"]);
    nextFrame();
    expect(calls[1]).toEqual(["drag_bar", { dx: 30, dy: 10 }]);
  });

  it("moves the bar once a frame, to the latest offset", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 110, 100);
    pointer(root, "pointermove", 150, 90);
    nextFrame();
    expect(calls.slice(1)).toEqual([["drag_bar", { dx: 50, dy: -10 }]]);
  });

  it("puts the bar where the pointer let go, then saves the spot", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 120, 100);
    pointer(root, "pointerup", 140, 120);
    expect(calls.slice(1)).toEqual([["drag_bar", { dx: 40, dy: 20 }], ["end_bar_drag", undefined]]);
    nextFrame();
    expect(calls).toHaveLength(3);
  });

  it("treats a small wobble as a click", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 102, 101);
    pointer(root, "pointerup", 102, 101);
    nextFrame();
    expect(calls).toEqual([]);
  });

  it("never drags from a button", () => {
    pointer(stop, "pointerdown", 100, 100);
    pointer(root, "pointermove", 160, 100);
    pointer(root, "pointerup", 160, 100);
    nextFrame();
    expect(calls).toEqual([]);
  });

  it("ignores moves once the pointer is up", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointerup", 100, 100);
    pointer(root, "pointermove", 160, 100);
    nextFrame();
    expect(calls).toEqual([]);
  });

  it("does nothing in a style that cannot move", () => {
    movable = false;
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 160, 100);
    empty.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
    nextFrame();
    expect(calls).toEqual([]);
  });
});

describe("resetting the bar", () => {
  it("sends the bar home on a double-click on an empty part", () => {
    empty.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
    expect(calls).toEqual([["reset_bar_spot", undefined]]);
  });

  it("leaves a double-click on a button alone", () => {
    stop.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
    expect(calls).toEqual([]);
  });
});
