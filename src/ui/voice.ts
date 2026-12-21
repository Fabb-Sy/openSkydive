import { asking, isRunning, type OverlayState } from "../core/overlayState";

/** Something that turns speech into text. The bar does not care which engine it is. */
export interface SpeechSource extends VoiceInfo {
  /** Only local Whisper can stay on for instructions while the task runs. */
  readonly duringTask?: boolean;
  /**
   * `ended` hears listening that stopped on its own, with why. A lasting stop leaves the source unavailable; after a
   * passing one it stays available, and the next `start` tries again.
   */
  start(onText: (text: string, final: boolean) => void, ended?: (reason: string) => void): void;
  stop(): void;
}

/** How `voice-ended` arrives from the app: `lasting` waits for a change in System Settings, `passing` may go away. */
export interface VoiceStopped {
  reason: string;
  kind: "lasting" | "passing";
}

/** What the bar shows about voice: whether it works, why not, and why listening stopped on its own. */
export interface VoiceInfo {
  readonly listening?: boolean;
  readonly available: boolean;
  readonly reason?: string | null;
  readonly stopped?: string | null;
  /** A spoken task too short to run on its own, kept in the entry: what to do with it. */
  readonly held?: string | null;
}

export const VOICE_UNAVAILABLE = "Voice is not available here";

/** GPT-Live is conversation only. Stop local task dictation as soon as the user requests it. */
export const blocksDictation = (voice: OverlayState["liveVoice"]): boolean => voice.on || voice.opening === "gpt-live";

export interface VoiceSink {
  heard(text: string): void;
  submit(text: string): void;
  stop?(): void;
  /** A finished sentence too short to run as a task was put in the entry instead: draw the bar again. */
  held?(text: string): void;
  /** Listening stopped on its own: draw the bar again so it shows why. */
  ended?(reason: string): void;
}

const CJK = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/gu;

/**
 * True for a spoken task too short to run without a look: one word, or two characters or fewer of Chinese, Japanese
 * or Korean (a character counts as half a word). A task names something to do and what to do it to. A recognizer
 * listening in the wrong language turned a whole English sentence into "英语" (2 characters), which then ran.
 */
export function tooShortToRun(text: string): boolean {
  const plain = text.replace(/[\p{P}\p{S}]/gu, " ");
  const characters = plain.match(CJK)?.length ?? 0;
  const words = plain.replace(CJK, " ").split(/\s+/).filter((word) => word !== "").length;
  return words + characters / 2 < 1.5;
}

export const heldNote = (text: string): string =>
  `Heard \u201c${text}\u201d. That is short for a task: press Enter to run it, or say or type more.`;

const STOP_WORDS = new Set(["stop", "berhenti", "stop dulu", "batal", "cancel"]);

/** The prompt takes new tasks. During a run local Whisper takes instructions, never approval answers. */
export class VoiceLink {
  private session: symbol | null = null;
  private running = false;
  private heldText: string | null = null;

  constructor(
    private readonly source: SpeechSource,
    private readonly sink: VoiceSink,
  ) {}

  get available(): boolean {
    return this.source.available;
  }

  get listening(): boolean {
    return this.session !== null && this.available && !this.source.stopped;
  }

  /** The note for a spoken task kept in the entry, or null. */
  get held(): string | null {
    return this.heldText === null ? null : heldNote(this.heldText);
  }

  update(state: OverlayState): void {
    this.running = this.source.duringTask === true && isRunning(state.phase) && !asking(state);
    if (this.running) this.heldText = null;
    const wanted = !blocksDictation(state.liveVoice) && this.available && state.micOn && (state.phase === "prompt" || this.running);
    if (wanted === (this.session !== null)) return;
    // A final result can arrive after stop(), even after cancelling the preview restarted dictation.
    const session = wanted ? Symbol() : null;
    this.session = session;
    this.heldText = null;
    if (session !== null) {
      this.source.start(
        (text, final) => { if (this.session === session) this.onText(text, final); },
        // The session stays set: no new start until the prompt closes or the mic is turned off and on, so a
        // passing stop is tried again when the person asks, not in a loop. A lasting one makes the source unavailable.
        (reason) => { if (this.session === session) this.sink.ended?.(reason); },
      );
    } else this.source.stop();
  }

  private onText(text: string, final: boolean): void {
    this.heldText = null;
    if (!final) {
      if (!this.running) this.sink.heard(text);
      return;
    }
    const said = text.trim();
    if (said === "") return;
    if (this.running) {
      const words = said.toLowerCase().replace(/\p{P}+/gu, " ").trim().replace(/\s+/g, " ");
      if (STOP_WORDS.has(words)) return this.sink.stop?.();
      if (words) this.sink.submit(said);
      return;
    }
    if (!tooShortToRun(said)) return this.sink.submit(said);
    this.heldText = said;
    this.sink.heard(said);
    this.sink.held?.(said);
  }
}

interface RecognitionResult {
  isFinal: boolean;
  0: { transcript: string };
}
interface Recognition {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: { resultIndex: number; results: ArrayLike<RecognitionResult> }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}
type RecognitionClass = new () => Recognition;

/** The web view's own speech recognition, where the platform provides it. */
export class WebSpeechSource implements SpeechSource {
  private recognition: Recognition | null = null;
  private readonly Recognition: RecognitionClass | undefined;

  constructor(scope: Record<string, unknown> = window as unknown as Record<string, unknown>) {
    this.Recognition = (scope["SpeechRecognition"] ?? scope["webkitSpeechRecognition"]) as RecognitionClass | undefined;
  }

  get available(): boolean {
    return this.Recognition !== undefined;
  }

  start(onText: (text: string, final: boolean) => void): void {
    if (this.Recognition === undefined) return;
    const recognition = new this.Recognition();
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.lang = navigator.language;
    recognition.onresult = (event) => {
      let text = "";
      let final = false;
      for (let i = 0; i < event.results.length; i++) {
        const result = event.results[i] as RecognitionResult;
        text += result[0].transcript;
        final ||= result.isFinal;
      }
      onText(text, final);
    };
    recognition.onend = () => {
      if (this.recognition === recognition) recognition.start();
    };
    this.recognition = recognition;
    try {
      recognition.start();
    } catch {
      this.recognition = null;
    }
  }

  stop(): void {
    const recognition = this.recognition;
    this.recognition = null;
    recognition?.stop();
  }
}

/** What the native listener needs from the desktop shell. */
export interface VoiceShell {
  invoke(command: string, args?: Record<string, unknown>): Promise<unknown>;
  listen(event: string, handler: (payload: unknown) => void): () => void;
}

/** Whether the native listener works here, and if not, why (from `voice_status`). */
export interface VoiceStatus {
  available: boolean;
  reason: string | null;
}

/**
 * The app's own listener: macOS speech recognition or local Whisper on Windows.
 * WKWebView's speech recognition gives no text inside the app, so on macOS this replaces `WebSpeechSource`.
 */
export class NativeSpeechSource implements SpeechSource, VoiceInfo {
  private unlisten: (() => void)[] = [];
  private stoppedWhy: string | null = null;

  constructor(
    private readonly shell: VoiceShell,
    private status: VoiceStatus,
    private readonly locale: string,
    readonly duringTask = false,
  ) {}

  get available(): boolean {
    return this.status.available;
  }

  /** Why voice is not available, for the greyed-out mic. */
  get reason(): string | null {
    return this.status.reason;
  }

  /** Why listening last stopped on its own (Dictation off, no microphone), or null since it started again. */
  get stopped(): string | null {
    return this.stoppedWhy;
  }

  start(onText: (text: string, final: boolean) => void, ended?: (reason: string) => void): void {
    this.stop();
    this.stoppedWhy = null;
    this.unlisten = [
      this.shell.listen("voice-text", (payload) => {
        const heard = payload as { text: string; final: boolean };
        onText(heard.text, heard.final);
      }),
      this.shell.listen("voice-ended", (payload) => {
        const { reason, kind } = payload as VoiceStopped;
        this.stoppedWhy = reason;
        // Anything but a named passing stop is taken as lasting: greying the mic out is the safe side.
        if (kind !== "passing") this.status = { available: false, reason };
        this.stop();
        ended?.(reason);
      }),
    ];
    this.shell.invoke("voice_start", { locale: this.locale }).catch((error: unknown) => {
      console.warn(`Voice did not start: ${String(error)}`);
    });
  }

  stop(): void {
    if (this.unlisten.length === 0) return;
    for (const unlisten of this.unlisten) unlisten();
    this.unlisten = [];
    void this.shell.invoke("voice_stop").catch(() => {});
  }
}

/**
 * The listener for this platform: the app's own on macOS; on Windows the app's local Whisper when its model is on this
 * computer (nothing leaves it), else the webview's, as on Linux.
 */
export async function speechSourceFor(platform: string, shell: VoiceShell | null, locale: string): Promise<SpeechSource & VoiceInfo> {
  if ((platform !== "mac" && platform !== "windows") || shell === null) return new WebSpeechSource();
  let status: VoiceStatus;
  try {
    status = (await shell.invoke("voice_status", { locale })) as VoiceStatus;
  } catch (error) {
    status = { available: false, reason: String(error) };
  }
  if (platform === "windows" && !status.available) return new WebSpeechSource();
  return new NativeSpeechSource(shell, status, locale, platform === "windows");
}
