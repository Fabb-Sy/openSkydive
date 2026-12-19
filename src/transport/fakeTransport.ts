import type { AgentCommand, AgentEvent, Mode } from "../core/protocol";
import type { AgentTransport, EventListener } from "./transport";

type Beat = { after: number; event: (task: string) => AgentEvent };

const THINK_MS = 1200;
const STEP_MS = 1400;
const STEPS = ["Reading the window", "Clicking Export", "Choosing PDF", "Saving to Desktop"];
const POINTERS = [
  { title: "Click Export, top right", label: "1 · Click here", x: 1088, y: 295 },
  { title: "Then choose PDF in the menu", label: "2 · PDF is in this menu", x: 1042, y: 362 },
];
const ASKS_BEFORE = /\b(send|delete|pay)\b/i;
/** A request about an area asks with a picture of it, as watch_and_click's area mode does. */
const ASKS_ABOUT_AREA = /\barea\b/i;
/** A 48x30 PNG: a window with the area outlined. */
const AREA_PREVIEW =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADAAAAAeCAIAAADlxgqWAAAAS0lEQVR42mNw8woZVIhh1EGjDqLUQSfOXBlUaKg56OsyZaojSh1E3QAYddCog0YdNOqgUQeNOmjUQYPPQYOr+THaYhx10KiDhp+DAJ+W5h4gCQAXAAAAAElFTkSuQmCC";

const done = (summary: string, steps: number): Beat => ({
  after: STEP_MS,
  event: (task) => ({ type: "done", task, summary, steps }),
});

type Ask = "none" | "risky" | "area";

const QUESTIONS: Record<Exclude<Ask, "none">, (task: string) => AgentEvent> = {
  risky: (task) => ({ type: "confirm", task, id: "c1", question: "Send this reply?", allow: "Send" }),
  area: (task) => ({
    type: "confirm",
    task,
    id: "c1",
    question: "Allow clicks inside the outlined area of Ledger?",
    allow: "Allow",
    preview: AREA_PREVIEW,
    screen_text: ["Invoices", "Row 3 · Paid"],
    target: "the lit cell in row 3",
  }),
};

function actScript(dry: boolean, ask: Ask): Beat[] {
  const steps = STEPS.map<Beat>((title, index) => ({
    after: index === 0 ? THINK_MS : STEP_MS,
    event: (task) => ({ type: "step", task, n: index + 1, title: dry ? `Would: ${title}` : title, dry }),
  }));
  if (ask !== "none" && !dry) return [...steps, { after: STEP_MS, event: QUESTIONS[ask] }];
  return [...steps, done(dry ? "Dry run: 4 steps planned, nothing clicked" : "Saved Q3-revenue.pdf to Desktop", STEPS.length)];
}

function guideScript(): Beat[] {
  return POINTERS.map<Beat>((pointer, index) => ({
    after: index === 0 ? THINK_MS : 0,
    event: (task) => ({ type: "guide", task, n: index + 1, total: POINTERS.length, shape: "circle", w: 116, h: 56, ...pointer }),
  }));
}

function askFor(text: string): Ask {
  if (ASKS_BEFORE.test(text)) return "risky";
  return ASKS_ABOUT_AREA.test(text) ? "area" : "none";
}

const scriptFor = (mode: Mode, text: string): Beat[] =>
  mode === "guide" ? guideScript() : actScript(mode === "dry", askFor(text));

/** A scripted agent. It lets the overlay run, and be tested, with no model and no desktop access. */
export class FakeTransport implements AgentTransport {
  private readonly listeners = new Set<EventListener>();
  private task: string | null = null;
  private queue: Beat[] = [];
  private timer: ReturnType<typeof setTimeout> | null = null;
  private paused = false;
  private mode: Mode = "act";

  onEvent(listener: EventListener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  send(command: AgentCommand): void {
    switch (command.type) {
      case "start":
        this.mode = command.mode;
        this.begin(command.task, scriptFor(command.mode, command.text));
        return;
      case "follow_up":
        // Words typed while the task runs: the demo agent takes none (as the classic agent), and says so.
        if (command.steer === true) return this.emit({ type: "steer", task: command.task, state: "not_taken" });
        this.begin(command.task, scriptFor(this.mode, command.text));
        return;
      case "stop":
        this.halt();
        this.emit({ type: "stopped", task: command.task });
        this.task = null;
        return;
      case "pause":
        this.paused = true;
        this.cancelTimer();
        this.emit({ type: "paused", task: command.task, reason: "You are using the window the agent needs", resumable: true });
        return;
      case "resume":
        this.paused = false;
        this.emit({ type: "resumed", task: command.task });
        this.schedule();
        return;
      case "answer":
        this.queue = [done(command.allow ? "Reply sent" : "Stopped before sending", STEPS.length)];
        this.schedule();
        return;
      case "set_mode":
        this.mode = command.mode;
        return;
    }
  }

  private begin(task: string, script: Beat[]): void {
    this.halt();
    this.task = task;
    this.queue = script;
    this.emit({ type: "thinking", task });
    this.schedule();
  }

  private halt(): void {
    this.cancelTimer();
    this.queue = [];
    this.paused = false;
  }

  private cancelTimer(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  private schedule(): void {
    const beat = this.queue[0];
    const task = this.task;
    if (beat === undefined || task === null || this.paused) return;
    this.timer = setTimeout(() => {
      this.queue = this.queue.slice(1);
      this.emit(beat.event(task));
      this.schedule();
    }, beat.after);
  }

  private emit(event: AgentEvent): void {
    for (const listener of this.listeners) listener(event);
  }
}
