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
/** A pointer event; a move reports the main button held unless `buttons` says otherwise. */
const pointer = (target: Element, type: string, screenX: number, screenY: number, buttons = type === "pointermove" ? 1 : 0): void => {
  target.dispatchEvent(new PointerEvent(type, { bubbles: true, button: 0, buttons, pointerId: 1, screenX, screenY }));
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

  it("ends the drag where it last was when the button was let go outside the window", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 130, 100);
    nextFrame();
    pointer(root, "pointermove", 400, 300, 0);
    pointer(root, "pointermove", 420, 300);
    nextFrame();
    expect(calls).toEqual([["begin_bar_drag", undefined], ["drag_bar", { dx: 30, dy: 0 }], ["end_bar_drag", undefined]]);
  });

  it("ends a cancelled drag where it last was, without the cancel's position", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 130, 100);
    nextFrame();
    pointer(root, "pointermove", 150, 100);
    pointer(root, "pointercancel", 0, 0);
    nextFrame();
    expect(calls).toEqual([["begin_bar_drag", undefined], ["drag_bar", { dx: 30, dy: 0 }], ["end_bar_drag", undefined]]);
  });

  it("ends the drag when the bar loses the pointer", () => {
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 130, 100);
    nextFrame();
    pointer(root, "lostpointercapture", 0, 0);
    pointer(root, "pointermove", 200, 100);
    nextFrame();
    expect(names()).toEqual(["begin_bar_drag", "drag_bar", "end_bar_drag"]);
  });

  it("lets the capture go quietly after a drag that ended normally", () => {
    const errors: unknown[] = [];
    const record = (event: ErrorEvent): void => {
      event.preventDefault();
      errors.push(event.error);
    };
    window.addEventListener("error", record);
    pointer(empty, "pointerdown", 100, 100);
    pointer(root, "pointermove", 130, 100);
    pointer(root, "pointerup", 130, 100);
    pointer(root, "lostpointercapture", 0, 0);
    pointer(root, "pointermove", 160, 100, 0);
    window.removeEventListener("error", record);
    expect(errors).toEqual([]);
    expect(names()).toEqual(["begin_bar_drag", "drag_bar", "end_bar_drag"]);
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
