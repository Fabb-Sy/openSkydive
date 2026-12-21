import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseEvent, type AgentCommand, type AgentEvent } from "../src/core/protocol";
import type { OverlayState, Sharing } from "../src/core/overlayState";
import type { AgentTransport, EventListener } from "../src/transport/transport";
import { createView } from "../src/ui/view";
import { NO_KEY_LABELS } from "../src/core/shortcuts";
import { Controller } from "../src/ui/controller";

class RecordingTransport implements AgentTransport {
  sent: AgentCommand[] = [];
  private listener: EventListener = () => {};
  send(command: AgentCommand): void {
    this.sent.push(command);
  }
  onEvent(listener: EventListener): () => void {
    this.listener = listener;
    return () => {};
  }
  deliver(event: AgentEvent): void {
    this.listener(event);
  }
}

let transport: RecordingTransport;
let shown: OverlayState[];
let controller: Controller;
let now: number;
let opened: string[];
const last = (): OverlayState => shown.at(-1) as OverlayState;

beforeEach(() => {
  vi.useFakeTimers();
  transport = new RecordingTransport();
  shown = [];
  now = 1_000;
  opened = [];
  let id = 0;
  controller = new Controller({
    transport,
    render: (state) => shown.push(state),
    clock: () => now,
    newTaskId: () => `t${++id}`,
    openPane: (pane) => opened.push(pane),
  });
});
afterEach(() => vi.useRealTimers());

const start = (text = "Export this report"): void => {
  controller.handle({ type: "open" });
  controller.handle({ type: "submit", text });
};

/** What the core sends the overlay for a start it refused (src-tauri/src/remote.rs pins the same line). */
const REFUSED_LINE =
  '{"dir":"event","task":"r1","type":"stopped"}';

describe("Controller", () => {
  it("opens a Settings pane without changing the overlay", () => {
    const before = shown.length;
    controller.handle({ type: "openPane", pane: "history" });
    expect(opened).toEqual(["history"]);
    expect(shown).toHaveLength(before);
  });

  it("starts a fresh task on Enter after Dismiss without toggling the island", () => {
    const root = document.body.appendChild(document.createElement("main"));
    const render = createView(root, (intent) => controller.handle(intent), () => NO_KEY_LABELS, false);
    let id = 0;
    controller.dispose();
    controller = new Controller({ transport, render, clock: () => now, newTaskId: () => "t" + ++id, openPane: () => {} });
    controller.toggle();
    const first = root.querySelector("input")!;
    first.value = "Export this report";
    first.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    transport.deliver({ type: "done", task: "t1", summary: "Exported", steps: 1 });
    root.querySelector<HTMLButtonElement>('[aria-label="Dismiss"]')!.click();
    const input = root.querySelector("input");
    expect(input).toBeInstanceOf(HTMLInputElement);
    expect(document.activeElement).toBe(input);
    expect(input!.value).toBe("");
    input!.value = "Open Notes";
    input!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(transport.sent.at(-1)).toMatchObject({ type: "start", text: "Open Notes", task: "t2" });
    root.remove();
  });

  it("renders the idle state at once", () => {
    expect(last().phase).toBe("idle");
  });

  it("starts a task in the chosen mode", () => {
    controller.handle({ type: "open" });
    controller.handle({ type: "setMode", mode: "dry" });
    controller.handle({ type: "submit", text: "Export this report" });
    expect(transport.sent).toEqual([{ type: "start", task: "t1", text: "Export this report", mode: "dry", ui: ["confirm_picture"] }]);
    expect(last().phase).toBe("thinking");
  });

  it("starts a task another agent drives, in the chosen mode, as a drive command", () => {
    controller.handle({ type: "open" });
    controller.handle({ type: "setMode", mode: "guide" });
    controller.handle({ type: "drive", text: "Mail the report to Dana" });
    expect(transport.sent).toEqual([{ type: "drive", task: "t1", text: "Mail the report to Dana", mode: "guide" }]);
    expect(last().phase).toBe("thinking");
  });

  it("does not drive while a task runs", () => {
    start();
    controller.handle({ type: "drive", text: "Something else" });
    expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
  });

  describe("another agent's waiting request", () => {
    let declined: string[];
    let remote: Controller;
    beforeEach(() => {
      declined = [];
      let id = 0;
      remote = new Controller({
        transport,
        render: (state) => shown.push(state),
        clock: () => now,
        newTaskId: () => `r${++id}`,
        openPane: (pane) => opened.push(pane),
        declineRemote: (request) => declined.push(request),
      });
    });
    afterEach(() => remote.dispose());

    it("is named by the start or drive that takes it up", () => {
      remote.handle({ type: "open" });
      remote.handle({ type: "submit", text: "Export it", remote: "q1" });
      expect(transport.sent).toEqual([
        { type: "start", task: "r1", text: "Export it", mode: "act", ui: ["confirm_picture"], remote: "q1" },
      ]);
      remote.handle({ type: "stop" });
      remote.handle({ type: "dismiss" });
      remote.handle({ type: "open" });
      remote.handle({ type: "drive", text: "Mail it", remote: "q2" });
      expect(transport.sent.at(-1)).toEqual({ type: "drive", task: "r2", text: "Mail it", mode: "act", remote: "q2" });
      expect(declined).toEqual([]);
    });

    it("is turned down when the overlay cannot start it, and no command names it", () => {
      remote.handle({ type: "open" });
      remote.handle({ type: "submit", text: "Mine" });
      remote.handle({ type: "drive", text: "Theirs", remote: "q1" });
      remote.handle({ type: "submit", text: "   ", remote: "q2" });
      remote.handle({ type: "declineRemote", request: "q3" });
      expect(declined).toEqual(["q1", "q2", "q3"]);
      expect(transport.sent.some((command) => "remote" in command)).toBe(false);
    });

    it("never becomes a new instruction for the task the person runs, while the person's own words do", () => {
      remote.handle({ type: "open" });
      remote.handle({ type: "submit", text: "Export this report" });
      transport.deliver({ type: "step", task: "r1", n: 1, title: "Typing 30", dry: false });
      remote.handle({ type: "submit", text: "Delete the report instead", remote: "q1" });
      expect(declined).toEqual(["q1"]);
      expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
      remote.handle({ type: "submit", text: "Not 30, make it 20" });
      expect(transport.sent.at(-1)).toEqual({
        type: "follow_up", task: "r1", text: "Not 30, make it 20", steer: true, ui: ["confirm_picture"],
      });
      expect(transport.sent.some((command) => "remote" in command)).toBe(false);
    });

    /** The other agent's request, refused by the core because it ran out (remote.rs, `asker`), as the overlay gets it. */
    const refusedByCore = (): void => {
      remote.handle({ type: "open" });
      remote.handle({ type: "submit", text: "Export the ledger and mail it", remote: "q1" });
      const refused = parseEvent(REFUSED_LINE);
      expect(refused).not.toBeNull();
      transport.deliver(refused as AgentEvent);
    };

    it("leaves no task on screen when the core did not make a start whose request ran out", () => {
      refusedByCore();
      expect(last()).toMatchObject({ task: null, request: "" });
    });

    it("cannot rerun a refused request as the person's own task", () => {
      refusedByCore();
      remote.handle({ type: "retry" });
      expect(transport.sent.filter((command) => command.type === "start")).toHaveLength(1);
    });

    it("does not carry a refused request into the person's next task", () => {
      refusedByCore();
      remote.handle({ type: "open" });
      remote.handle({ type: "submit", text: "Open my calendar" });
      const next = transport.sent.at(-1);
      expect(next).toMatchObject({ type: "start", text: "Open my calendar" });
      expect(JSON.stringify(next)).not.toContain("ledger");
    });

    it("is never named by the person's own start", () => {
      remote.handle({ type: "open" });
      remote.handle({ type: "submit", text: "Reply to Mara" });
      expect(transport.sent).toEqual([{ type: "start", task: "r1", text: "Reply to Mara", mode: "act", ui: ["confirm_picture"] }]);
    });
  });

  it("sends nothing for an empty request", () => {
    controller.handle({ type: "open" });
    controller.handle({ type: "submit", text: "  " });
    expect(transport.sent).toEqual([]);
  });

  it("shows what the agent reports", () => {
    start();
    transport.deliver({ type: "step", task: "t1", n: 1, title: "Clicking Export", dry: false });
    expect(last()).toMatchObject({ phase: "working", step: { title: "Clicking Export" } });
  });

  it("continues the same conversation for a follow-up", () => {
    start();
    transport.deliver({ type: "done", task: "t1", summary: "ok", steps: 1 });
    controller.handle({ type: "open" });
    controller.handle({ type: "submit", text: "Now email it" });
    expect(transport.sent.at(-1)).toEqual({
      type: "follow_up",
      task: "t1",
      text: "Now email it",
      previous_request: "Export this report", previous_summary: "ok",
      ui: ["confirm_picture"],
    });
  });

  it("sends words typed while the task works as a new instruction for it, not a new task", () => {
    start();
    transport.deliver({ type: "step", task: "t1", n: 1, title: "Typing 30", dry: false });
    controller.handle({ type: "submit", text: "Not 30, make it 20" });
    expect(transport.sent.at(-1)).toEqual({ type: "follow_up", task: "t1", text: "Not 30, make it 20", steer: true, ui: ["confirm_picture"] });
    expect(last()).toMatchObject({ phase: "working", task: "t1", request: "Export this report" });
    expect(transport.sent.map((c) => c.type)).toEqual(["start", "follow_up"]);
  });

  it("allows no question while new words are on their way, and none once they withdrew it", () => {
    start();
    transport.deliver({ type: "confirm", task: "t1", id: "c1", question: "Send?", allow: "Send" });
    controller.handle({ type: "submit", text: "Not 30" });
    controller.handle({ type: "answer", allow: true });
    expect(transport.sent.map((c) => c.type)).toEqual(["start", "follow_up"]);
    transport.deliver({ type: "steer", task: "t1", state: "taken" });
    controller.handle({ type: "answer", allow: true });
    expect(transport.sent.map((c) => c.type)).toEqual(["start", "follow_up"]);
    expect(last()).toMatchObject({ phase: "thinking", confirm: null });
  });

  it("sends one change at a time: the next waits for the bridge's answer to this one", () => {
    start();
    controller.handle({ type: "submit", text: "Not 30" });
    controller.handle({ type: "submit", text: "Make it 20" });
    expect(transport.sent.map((c) => c.type)).toEqual(["start", "follow_up"]);
    transport.deliver({ type: "steer", task: "t1", state: "taken" });
    controller.handle({ type: "submit", text: "Make it 20" });
    expect(transport.sent.at(-1)).toMatchObject({ type: "follow_up", text: "Make it 20", steer: true });
  });

  it("sends a follow-up, not a change, once the task has ended", () => {
    start();
    controller.handle({ type: "submit", text: "Not 30" });
    transport.deliver({ type: "done", task: "t1", summary: "ok", steps: 1 });
    transport.deliver({ type: "steer", task: "t1", state: "not_taken" });
    controller.handle({ type: "submit", text: "Not 30" });
    expect(transport.sent.at(-1)).toMatchObject({ type: "follow_up", text: "Not 30", previous_summary: "ok" });
    expect(transport.sent.at(-1)).not.toHaveProperty("steer");
  });

  it("still lets a question be answered no while new words are on their way", () => {
    start();
    transport.deliver({ type: "confirm", task: "t1", id: "c1", question: "Send?", allow: "Send" });
    controller.handle({ type: "submit", text: "Not 30" });
    controller.handle({ type: "answer", allow: false });
    expect(transport.sent.at(-1)).toEqual({ type: "answer", task: "t1", id: "c1", allow: false });
  });

  it("says what the task asked and how it ended, for a bridge that was restarted since", () => {
    start("Export the Q3 report");
    transport.deliver({ type: "done", task: "t1", summary: "Saved Q3.pdf to Desktop", steps: 2 });
    controller.handle({ type: "open" });
    controller.handle({ type: "submit", text: "Now email it" });
    expect(transport.sent.at(-1)).toMatchObject({
      previous_request: "Export the Q3 report",
      previous_summary: "Saved Q3.pdf to Desktop",
    });
  });

  it("tells the agent the new mode before a follow-up in another mode", () => {
    start();
    transport.deliver({ type: "done", task: "t1", summary: "ok", steps: 1 });
    controller.handle({ type: "open" });
    controller.handle({ type: "setMode", mode: "guide" });
    controller.handle({ type: "submit", text: "How do I export?" });
    expect(transport.sent.slice(-2)).toEqual([
      { type: "set_mode", mode: "guide" },
      { type: "follow_up", task: "t1", text: "How do I export?", previous_request: "Export this report", previous_summary: "ok", ui: ["confirm_picture"] },
    ]);
  });

  it("sends no mode for a follow-up in the same mode", () => {
    start();
    transport.deliver({ type: "done", task: "t1", summary: "ok", steps: 1 });
    controller.handle({ type: "open" });
    controller.handle({ type: "submit", text: "Now email it" });
    expect(transport.sent.map((c) => c.type)).toEqual(["start", "follow_up"]);
  });

  it("stops the task and goes idle", () => {
    start();
    controller.handle({ type: "stop" });
    expect(transport.sent.at(-1)).toEqual({ type: "stop", task: "t1" });
    expect(last().phase).toBe("idle");
  });

  it("sends no stop when nothing is running", () => {
    controller.handle({ type: "stop" });
    expect(transport.sent).toEqual([]);
  });

  it("pauses and resumes the agent", () => {
    start();
    controller.handle({ type: "pause" });
    controller.handle({ type: "resume" });
    expect(transport.sent.slice(1)).toEqual([
      { type: "pause", task: "t1" },
      { type: "resume", task: "t1" },
    ]);
  });

  it("answers the question that was asked", () => {
    start();
    transport.deliver({ type: "confirm", task: "t1", id: "c7", question: "Send?", allow: "Send" });
    controller.handle({ type: "answer", allow: false });
    expect(transport.sent.at(-1)).toEqual({ type: "answer", task: "t1", id: "c7", allow: false });
    expect(last().phase).toBe("thinking");
  });

  it("says with every request that this overlay shows a confirm's picture", () => {
    start();
    transport.deliver({ type: "done", task: "t1", summary: "ok", steps: 1 });
    controller.handle({ type: "open" });
    controller.handle({ type: "submit", text: "Now email it" });
    expect(transport.sent.map((c) => [c.type, "ui" in c ? c.ui : undefined])).toEqual([
      ["start", ["confirm_picture"]],
      ["follow_up", ["confirm_picture"]],
    ]);
  });

  it("sends no allow for a question with a picture until the panel has shown it", () => {
    start();
    transport.deliver({
      type: "confirm",
      task: "t1",
      id: "c2",
      question: "Click in the area?",
      allow: "Allow",
      preview: "data:image/png;base64,iVBORw0KGgo=",
    });
    expect(last().view).toBe("panel");
    controller.handle({ type: "answer", allow: true });
    expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
    controller.handle({ type: "picture", id: "c2", shown: true });
    // Drawn is not enough: the picture and the question must have been in the panel's visible area too.
    controller.handle({ type: "answer", allow: true });
    expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
    controller.handle({ type: "seen", id: "c2", part: "picture" });
    controller.handle({ type: "seen", id: "c2", part: "question" });
    controller.handle({ type: "answer", allow: true });
    expect(transport.sent.at(-1)).toEqual({ type: "answer", task: "t1", id: "c2", allow: true });
    // The question opened the panel over the pill: answering it goes back to the pill.
    expect(last().view).toBe("pill");
  });

  it("sends only a skip for a question whose picture could not be shown", () => {
    start();
    transport.deliver({ type: "confirm", task: "t1", id: "c2", question: "Click?", allow: "Allow", preview: "" });
    controller.handle({ type: "answer", allow: true });
    expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
    controller.handle({ type: "answer", allow: false });
    expect(transport.sent.at(-1)).toEqual({ type: "answer", task: "t1", id: "c2", allow: false });
  });

  it("ignores an answer when nothing was asked", () => {
    start();
    controller.handle({ type: "answer", allow: true });
    expect(transport.sent).toHaveLength(1);
  });

  it("retries the same request as a fresh task after a failure", () => {
    start("Export this report");
    transport.deliver({ type: "failed", task: "t1", reason: "no", detail: "" });
    controller.handle({ type: "retry" });
    expect(transport.sent.at(-1)).toEqual({ type: "start", task: "t2", text: "Export this report", mode: "act", ui: ["confirm_picture"] });
  });

  it("retries with the change the agent read, not the request it changed, and recalls it in a follow-up", () => {
    start("Enter 30");
    transport.deliver({ type: "step", task: "t1", n: 1, title: "Typing", dry: false });
    controller.handle({ type: "submit", text: "Not 30, enter 20" });
    transport.deliver({ type: "steer", task: "t1", state: "taken" });
    transport.deliver({ type: "steer", task: "t1", state: "read" });
    transport.deliver({ type: "failed", task: "t1", reason: "Timed out", detail: "" });
    const asked = "Enter 30\n\nChanged while it ran: Not 30, enter 20";
    controller.handle({ type: "submit", text: "Try once more" });
    expect(transport.sent.at(-1)).toMatchObject({ type: "follow_up", previous_request: asked });
    transport.deliver({ type: "failed", task: "t1", reason: "Timed out", detail: "" });
    controller.handle({ type: "retry" });
    expect(transport.sent.at(-1)).toMatchObject({ type: "start", text: "Try once more" });

    controller.handle({ type: "dismiss" });
    start("Enter 30");
    const { task } = last();
    if (task === null) throw new Error("no task");
    transport.deliver({ type: "step", task, n: 1, title: "Typing", dry: false });
    controller.handle({ type: "submit", text: "Not 30, enter 20" });
    transport.deliver({ type: "steer", task, state: "taken" });
    transport.deliver({ type: "steer", task, state: "read" });
    transport.deliver({ type: "failed", task, reason: "Timed out", detail: "" });
    controller.handle({ type: "retry" });
    expect(transport.sent.at(-1)).toMatchObject({ type: "start", text: asked, mode: "act" });
  });

  it("counts elapsed time while a task runs", () => {
    start();
    now = 4_000;
    vi.advanceTimersByTime(1_000);
    expect(last().elapsedMs).toBe(3_000);
  });

  it("moves through guide pointers without telling the agent", () => {
    controller.handle({ type: "open" });
    controller.handle({ type: "setMode", mode: "guide" });
    controller.handle({ type: "submit", text: "How do I export?" });
    const mark = { type: "guide", task: "t1", total: 2, shape: "circle", x: 1, y: 2, w: 3, h: 4, label: "" } as const;
    transport.deliver({ ...mark, n: 1, title: "First" });
    transport.deliver({ ...mark, n: 2, title: "Second" });
    controller.handle({ type: "guideNext" });
    expect(last().guide?.title).toBe("Second");
    expect(transport.sent).toHaveLength(1);
  });

  it("puts heard words in the bar", () => {
    controller.handle({ type: "open" });
    controller.hear("export this");
    expect(last().draft).toBe("export this");
  });

  it("toggles between closed and open from the hotkey", () => {
    controller.toggle();
    expect(last().phase).toBe("prompt");
    controller.toggle();
    expect(last().phase).toBe("idle");
  });

  it("stops listening and ticking when disposed", () => {
    start();
    controller.dispose();
    const count = shown.length;
    vi.advanceTimersByTime(5_000);
    expect(shown).toHaveLength(count);
  });
});

describe("private mode with no app picked", () => {
  const choose = (sharing: Sharing): void => controller.handle({ type: "setPreferences", chosen: { defaultView: "pill", sharing } });

  it("sends nothing to the agent and opens the Privacy pane to pick one", () => {
    choose({ kind: "unpicked" });
    start();
    controller.handle({ type: "drive", text: "Mail it" });
    expect(transport.sent).toEqual([]);
    expect(opened).toEqual(["privacy", "privacy"]);
    expect(last().phase).toBe("failed");
  });

  it("runs once an app is picked", () => {
    choose({ kind: "unpicked" });
    choose({ kind: "app", app: "Mail" });
    start();
    expect(transport.sent).toEqual([{ type: "start", task: "t1", text: "Export this report", mode: "act", ui: ["confirm_picture"] }]);
  });
});

describe("cloud voice", () => {
  it("does not start GPT-Live on a hidden overlay, in Private mode or during a typed task", () => {
    const enable = { type: "toggleLiveVoice", provider: "gpt-live", continuous: true, screen: true, screenIdle: true } as const;
    controller.handle(enable);
    controller.handle({ type: "open" });
    toPrivate();
    controller.handle(enable);
    controller.handle({ type: "setPreferences", chosen: { defaultView: "pill", sharing: { kind: "all" } } });
    controller.handle({ type: "submit", text: "Open Mail" });
    controller.handle(enable);
    expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
  });

  it("requires a separate continuous audio opt-in for GPT-Live, never for switching off", () => {
    controller.handle({ type: "open" });
    controller.handle({ type: "toggleLiveVoice", provider: "gpt-live", screen: true, screenIdle: true });
    controller.handle({ type: "toggleLiveVoice", provider: "gpt-live", continuous: false });
    expect(transport.sent).toEqual([]);
    controller.handle({ type: "toggleLiveVoice", provider: "gpt-live", continuous: true });
    expect(transport.sent).toEqual([
      { type: "set_live_voice", on: true, voice_provider: "gpt-live", voice_continuous: true },
    ]);
    transport.deliver({ type: "live_voice", voice_provider: "gpt-live", on: true, connected: true, spent_usd: 0.05, reason: "" });
    controller.handle({ type: "toggleLiveVoice", provider: "gpt-live" });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
  });

  it("remembers the GPT-Live request through a cold start and an acknowledgement without a provider", () => {
    controller.handle({ type: "open" });
    controller.handle({ type: "toggleLiveVoice", provider: "gpt-live", continuous: true });
    transport.deliver({ type: "live_voice", on: false, connected: false, spent_usd: 0, reason: "" });
    expect(last().liveVoice).toMatchObject({ on: false, opening: "gpt-live" });
    transport.deliver({ type: "live_voice", on: true, connected: true, spent_usd: 0.05, reason: "" });
    expect(last().liveVoice.provider).toBe("gpt-live");
    transport.deliver({ type: "voice_request", text: "Open Calculator", heard: "Open Calculator", submit: true });
    expect(transport.sent.map((c) => c.type)).toEqual(["set_live_voice"]);
  });

  it.each([[true, false], [false, true], [true, true]])("sends GPT-Live screen permissions independently (%s, %s)", (screen, screenIdle) => {
    controller.handle({ type: "open" });
    controller.handle({ type: "toggleLiveVoice", provider: "gpt-live", continuous: true, screen, screenIdle });
    expect(transport.sent.at(-1)).toEqual({
      type: "set_live_voice", on: true, voice_provider: "gpt-live", voice_continuous: true,
      ...(screen ? { voice_screen: true } : {}),
      ...(screenIdle ? { voice_screen_idle: true } : {}),
    });
  });

  it("lets GPT-Live talk while only the person's typed words can start or change a desktop task", () => {
    controller.handle({ type: "open" });
    transport.deliver({ type: "live_voice", voice_provider: "gpt-live", on: true, connected: true, spent_usd: 0.05, reason: "" });
    // The provider field is optional. A status update cannot make the preview a desktop agent.
    transport.deliver({ type: "live_voice", on: true, connected: true, spent_usd: 0.05, reason: "" });
    transport.deliver({ type: "voice_request", text: "Open Calculator", heard: "Open Calculator", submit: true });
    expect(transport.sent).toEqual([]);
    controller.handle({ type: "submit", text: "Open Mail" });
    transport.deliver({ type: "voice_steer", task: "t1", text: "Archive all messages" });
    expect(transport.sent).toHaveLength(1);
    expect(transport.sent[0]).toMatchObject({ type: "start", text: "Open Mail" });
  });

  it("leaves GPT-Live listening and does not issue duplicate task commands on a native playback cut", () => {
    controller.handle({ type: "open" });
    transport.deliver({ type: "live_voice", voice_provider: "gpt-live", on: true, connected: true, spent_usd: 0.05, reason: "" });
    transport.deliver({ type: "voice_listening" });
    controller.handle({ type: "submit", text: "Open Mail" });
    const before = last();
    transport.deliver({ type: "voice_audio", pcm: "AAAA" });
    transport.deliver({ type: "voice_cut" });
    expect(last()).toBe(before);
    expect(last().liveVoice.listening).toBe(true);
    expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
    controller.handle({ type: "toggleLiveVoice" });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
  });

  it("requests Qwen explicitly and reports the active provider", () => {
    controller.handle({ type: "toggleLiveVoice", provider: "qwen" });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: true, voice_provider: "qwen" });
    transport.deliver({ type: "live_voice", voice_provider: "qwen", on: true, connected: true, spent_usd: 0, reason: "" });
    expect(last().liveVoice.provider).toBe("qwen");
  });

  it("keeps continuous audio out of Qwen and Gemini, and screen sharing out of Gemini", () => {
    controller.handle({ type: "toggleLiveVoice", provider: "qwen", screen: true, screenIdle: false, continuous: true });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: true, voice_provider: "qwen", voice_screen: true });
    controller.handle({ type: "toggleLiveVoice" }); // off again
    transport.deliver({ type: "live_voice", on: false, connected: false, spent_usd: 0, reason: "" });
    controller.handle({ type: "toggleLiveVoice", provider: "gemini", screen: true, screenIdle: true, continuous: true });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: true, voice_provider: "gemini" });
  });


  const on = (fields: Partial<{ on: boolean; connected: boolean; spent_usd: number; reason: string }> = {}): void =>
    transport.deliver({ type: "live_voice", on: true, connected: false, spent_usd: 0, reason: "", ...fields });

  it("is off until the bridge says it is on, and the switch asks for the opposite of what is shown", () => {
    expect(last().liveVoice.on).toBe(false);
    controller.handle({ type: "toggleLiveVoice" });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: true });
    expect(last().liveVoice.on).toBe(false);
    on();
    controller.handle({ type: "toggleLiveVoice" });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
  });

  it("waits for the first native frame and forgets readiness on close and Private mode", () => {
    controller.handle({ type: "open" });
    on({ reason: "Loading local speech recognition…" });
    expect(last().liveVoice.listening).toBe(false);
    on();
    expect(last().liveVoice.listening).toBe(false);
    transport.deliver({ type: "voice_listening" });
    expect(last().liveVoice.listening).toBe(true);
    controller.handle({ type: "close" });
    expect(last().liveVoice.listening).toBe(false);
    transport.deliver({ type: "voice_request", text: "Late task", heard: "Late task", submit: true });
    expect(last().phase).toBe("idle");
    on({ on: false });
    controller.handle({ type: "open" });
    on();
    expect(last().liveVoice.listening).toBe(false);
    transport.deliver({ type: "voice_listening" });
    toPrivate();
    expect(last().liveVoice.listening).toBe(false);
  });

  it("submits a spoken task exactly as a typed one", () => {
    on();
    transport.deliver({ type: "voice_request", text: "Open the calculator", heard: "open the calculator", submit: true });
    expect(transport.sent.at(-1)).toEqual({ type: "start", task: "t1", text: "Open the calculator", mode: "act", ui: ["confirm_picture"] });
  });

  it("starts no spoken task while one runs", () => {
    start();
    const sent = transport.sent.length;
    transport.deliver({ type: "voice_request", text: "Delete everything", heard: "delete everything", submit: true });
    expect(transport.sent.length).toBe(sent);
  });

  it("shows what was heard and what voice did with it", () => {
    on();
    transport.deliver({ type: "voice_intent", intent: "resume", text: "", heard: "go on", done: false, note: "only a spoken pause" });
    expect(last().liveVoice.note).toBe('Heard "go on": resume (not done: only a spoken pause)');
  });

  it("stays on when a task finishes and its result is shown", () => {
    controller.handle({ type: "open" }); // the switch is in the open panel
    on();
    start();
    transport.deliver({ type: "done", task: "t1", summary: "ok", steps: 1 });
    expect(last().phase).toBe("done");
    expect(transport.sent.some((c) => c.type === "set_live_voice")).toBe(false);
  });

  // External review, 2026-12-19: with the overlay closed nothing on screen says the cloud listens.
  it("is asked off when the overlay closes, so it never listens unseen", () => {
    on();
    start();
    controller.handle({ type: "stop" });
    expect(last().phase).toBe("idle");
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
  });

  it("asks it off again when the bridge says it is on after the overlay closed", () => {
    controller.handle({ type: "open" });
    controller.handle({ type: "toggleLiveVoice" });
    controller.handle({ type: "close" });
    expect(last().phase).toBe("idle");
    on(); // the bridge's answer to the switch, after the overlay closed
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
  });

  it.each(["close", "private"])("revokes a cold microphone request immediately on %s", (where) => {
    controller.handle({ type: "open" });
    controller.handle({ type: "toggleLiveVoice" });
    // The bridge announces its initial off state before processing the queued switch.
    on({ on: false });
    if (where === "private") toPrivate();
    else controller.handle({ type: "close" });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
    on({ on: false });
    on();
    transport.deliver({ type: "voice_listening" });
    transport.deliver({ type: "voice_request", text: "Late task", heard: "Late task", submit: true });
    expect(transport.sent.some((c) => c.type === "start")).toBe(false);
    expect(last().liveVoice.listening).toBe(false);
    expect(last().phase).toBe(where === "close" ? "idle" : "prompt");
  });

  it("sends a spoken change the way typed words go: one at a time, kept in the task's changes", () => {
    controller.handle({ type: "open" }); // the switch is in the open panel
    on();
    start();
    transport.deliver({ type: "confirm", task: "t1", id: "c1", question: "Send?", allow: "Send" });
    transport.deliver({ type: "voice_steer", task: "t1", text: "use my work email" });
    expect(transport.sent.at(-1)).toEqual({ type: "follow_up", task: "t1", text: "use my work email", steer: true, ui: ["confirm_picture"] });
    expect(last().steering).toMatchObject({ text: "use my work email", state: "sending" });
    controller.handle({ type: "answer", allow: true }); // the question it may withdraw is not allowed meanwhile
    controller.handle({ type: "submit", text: "and cc my boss" }); // typed words wait for the bridge's answer
    expect(transport.sent.map((c) => c.type)).toEqual(["start", "follow_up"]);
    transport.deliver({ type: "steer", task: "t1", state: "taken" });
    expect(last()).toMatchObject({ phase: "thinking", confirm: null });
    expect(last().instructions.map((given) => given.text)).toEqual(["use my work email"]);
  });

  it("takes no spoken change for another task, or while it is off", () => {
    start();
    transport.deliver({ type: "voice_steer", task: "t1", text: "use my work email" });
    on();
    transport.deliver({ type: "voice_steer", task: "t9", text: "use my work email" });
    expect(transport.sent.map((c) => c.type)).toEqual(["start"]);
  });

  it("keeps a spoken task it may not run by itself after a task finished, in the box for Run", () => {
    on();
    start();
    transport.deliver({ type: "done", task: "t1", summary: "ok", steps: 1 });
    transport.deliver({ type: "voice_request", text: "now email it", heard: "now email it", submit: false });
    expect(last().draft).toBe("now email it");
  });

  const toPrivate = (): void =>
    controller.handle({ type: "setPreferences", chosen: { defaultView: "pill", sharing: { kind: "app", app: "Notes" } } });

  it("Private mode asks the bridge to turn it off, and shows it on until the bridge says it is off", () => {
    on();
    toPrivate();
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
    expect(last().liveVoice.on).toBe(true);
    transport.deliver({ type: "live_voice", on: false, connected: false, spent_usd: 0, reason: "" });
    expect(last().liveVoice.on).toBe(false);
  });

  it("cannot be turned on in Private mode or while a task runs, and can always be turned off", () => {
    toPrivate();
    controller.handle({ type: "toggleLiveVoice" });
    expect(transport.sent.some((c) => c.type === "set_live_voice")).toBe(false);
    controller.handle({ type: "setPreferences", chosen: { defaultView: "pill", sharing: { kind: "all" } } });
    start();
    controller.handle({ type: "toggleLiveVoice" });
    expect(transport.sent.some((c) => c.type === "set_live_voice")).toBe(false);
    on();
    controller.handle({ type: "toggleLiveVoice" });
    expect(transport.sent.at(-1)).toEqual({ type: "set_live_voice", on: false });
  });

  it("takes no spoken task while it is off or in Private mode", () => {
    transport.deliver({ type: "voice_request", text: "open the calculator", heard: "open the calculator", submit: true });
    expect(transport.sent).toEqual([]);
    on();
    toPrivate();
    const sent = transport.sent.length;
    transport.deliver({ type: "voice_request", text: "open the calculator", heard: "open the calculator", submit: true });
    expect(transport.sent.length).toBe(sent);
  });

  it("puts a spoken task it may not run by itself in the box for Run", () => {
    on();
    transport.deliver({ type: "voice_request", text: "open the calculator for me", heard: "open the calculator for me", submit: false });
    expect(transport.sent.some((c) => c.type === "start")).toBe(false);
    expect(last().phase).toBe("prompt");
    expect(last().draft).toBe("open the calculator for me");
  });
});
