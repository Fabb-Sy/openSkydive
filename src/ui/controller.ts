import {
  adoptedRequest,
  canAllow,
  initialState,
  isRunning,
  reduce,
  takesSteering,
  type OverlayInput,
  type OverlayState,
  type Preferences,
} from "../core/overlayState";
import { OVERLAY_UI, type AgentCommand, type Mode } from "../core/protocol";
import type { AgentTransport } from "../transport/transport";
import type { Intent, Pane } from "../core/intent";
import { routeShortcut } from "../core/shortcutRouter";

const TICK_MS = 1000;

export interface ControllerDeps {
  transport: AgentTransport;
  render: (state: OverlayState) => void;
  clock: () => number;
  newTaskId: () => string;
  /** Shows the Settings window on a pane; the overlay itself does not change. */
  openPane: (pane: Pane) => void;
  /** Tells the core the overlay did not take up another agent's waiting request, so that agent hears it now. */
  declineRemote?: (request: string) => void;
  preferences?: Preferences;
}

/** Joins the three parts: intents and agent events go into the reducer; the result is drawn. */
export class Controller {
  private state: OverlayState;
  /** The mode the agent was last given; a follow-up in another mode must say so first. */
  private agentMode: Mode | null = null;
  private readonly unsubscribe: () => void;
  private readonly ticker: ReturnType<typeof setInterval>;

  constructor(private readonly deps: ControllerDeps) {
    this.state = initialState(deps.preferences ?? {});
    this.unsubscribe = deps.transport.onEvent((event) => this.apply(event));
    this.ticker = setInterval(() => this.tick(), TICK_MS);
    deps.render(this.state);
  }

  get current(): OverlayState {
    return this.state;
  }

  /** The global hotkey: opens the panel and takes the keyboard, or lets go of it again. */
  toggle(): void {
    const intent = routeShortcut("toggle", this.state);
    if (intent !== null) this.handle(intent);
  }

  handle(intent: Intent): void {
    switch (intent.type) {
      case "open":
        return this.apply({ type: "ui/open" });
      case "close":
        return this.apply({ type: "ui/close" });
      case "submit":
        return this.submit(intent.text, false, intent.remote);
      case "drive":
        return this.submit(intent.text, true, intent.remote);
      case "declineRemote":
        return this.deps.declineRemote?.(intent.request);
      case "stop":
        return this.stop();
      case "pause":
        return this.sendForTask((task) => ({ type: "pause", task }));
      case "resume":
        return this.sendForTask((task) => ({ type: "resume", task }));
      case "toggleMic":
        return this.apply({ type: "ui/toggleMic" });
      case "setMode":
        return this.apply({ type: "ui/setMode", mode: intent.mode });
      case "answer":
        return this.answer(intent.allow);
      case "picture":
        return this.apply({ type: intent.shown ? "ui/pictureShown" : "ui/pictureFailed", id: intent.id });
      case "seen":
        return this.apply({ type: "ui/partSeen", id: intent.id, part: intent.part });
      case "guideNext":
        return this.apply({ type: "ui/guideNext" });
      case "setPreferences":
        return this.apply({ type: "ui/setPreferences", chosen: intent.chosen });
      case "dismiss":
        return this.apply({ type: "ui/dismiss" });
      case "retry":
        return this.retry();
      case "openPane":
        return this.deps.openPane(intent.pane);
    }
  }

  /** Words heard so far, shown in the bar before they are run. */
  hear(text: string): void {
    this.apply({ type: "heard", task: "", text, final: false });
  }

  dispose(): void {
    this.unsubscribe();
    clearInterval(this.ticker);
  }

  private apply(input: OverlayInput): void {
    const next = reduce(this.state, input);
    if (next === this.state) return;
    this.state = next;
    this.deps.render(next);
  }

  /**
   * A driven task's steps come from another agent through MCP; openSkydive's own agent runs none of them. `remote`:
   * the waiting request of another agent this starts; the start names it, or the core hears it was not taken up.
   * Only the person's own words change a running task's course; another agent's request never does.
   */
  private submit(text: string, driven: boolean, remote?: string): void {
    if (!driven && remote === undefined && takesSteering(this.state)) return this.steer(text);
    const before = this.state;
    this.apply({ type: "ui/submit", task: this.deps.newTaskId(), text, at: this.deps.clock() });
    const { task, request, followUp, mode } = this.state;
    const taken = remote !== undefined && this.state !== before && task !== null && !followUp;
    if (remote !== undefined && !taken) this.deps.declineRemote?.(remote);
    if (this.state === before) return;
    // A request taken without a task is one Private mode held back until an app is picked.
    if (task === null) return this.deps.openPane("privacy");
    if (followUp && mode !== this.agentMode) this.deps.transport.send({ type: "set_mode", mode });
    const asked = taken ? { remote } : {};
    this.deps.transport.send(
      driven
        ? { type: "drive", task, text: request, mode, ...asked }
        : followUp
          ? {
              type: "follow_up",
              task,
              text: request,
              previous_request: adoptedRequest(before),
              previous_summary: before.message,
              ui: [...OVERLAY_UI],
            }
          : { type: "start", task, text: request, mode, ui: [...OVERLAY_UI], ...asked },
    );
    this.agentMode = mode;
  }

  /** Words typed while the task works: the agent takes them as its new instruction, in the same run. */
  private steer(text: string): void {
    const before = this.state;
    this.apply({ type: "ui/steer", text });
    const { steering } = this.state;
    if (this.state === before || steering === null) return;
    this.sendForTask((task) => ({ type: "follow_up", task, text: steering.text, steer: true, ui: [...OVERLAY_UI] }));
  }

  private stop(): void {
    if (isRunning(this.state.phase)) this.sendForTask((task) => ({ type: "stop", task }));
    this.apply({ type: "ui/stop" });
  }

  private answer(allow: boolean): void {
    const { confirm } = this.state;
    if (confirm === null) return;
    // No allow goes out for a question whose picture is not on screen, whoever asks.
    if (allow && !canAllow(this.state)) return;
    // A new instruction is on its way: the question it may withdraw is not allowed meanwhile.
    if (allow && this.state.steering?.state === "sending") return;
    this.sendForTask((task) => ({ type: "answer", task, id: confirm.id, allow }));
    this.apply({ type: "ui/answer", allow });
  }

  /** Runs the task again as it was last asked: with the changes the agent read while it ran. */
  private retry(): void {
    const request = adoptedRequest(this.state);
    this.apply({ type: "ui/dismiss" });
    this.apply({ type: "ui/open" });
    this.submit(request, false);
  }

  private tick(): void {
    if (isRunning(this.state.phase)) this.apply({ type: "ui/tick", at: this.deps.clock() });
  }

  private sendForTask(command: (task: string) => AgentCommand): void {
    if (this.state.task !== null) this.deps.transport.send(command(this.state.task));
  }
}
