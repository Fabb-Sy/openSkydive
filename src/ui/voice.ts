import type { OverlayState } from "../core/overlayState";

/** Something that turns speech into text. The bar does not care which engine it is. */
export interface SpeechSource {
  readonly available: boolean;
  start(onText: (text: string, final: boolean) => void): void;
  stop(): void;
}

export const VOICE_UNAVAILABLE = "Voice is not available here";

export interface VoiceSink {
  heard(text: string): void;
  submit(text: string): void;
}

/** Listens exactly while the prompt is open with the mic on; a finished sentence runs. */
export class VoiceLink {
  private listening = false;

  constructor(
    private readonly source: SpeechSource,
    private readonly sink: VoiceSink,
  ) {}

  get available(): boolean {
    return this.source.available;
  }

  update(state: OverlayState): void {
    const wanted = this.source.available && state.phase === "prompt" && state.micOn;
    if (wanted === this.listening) return;
    this.listening = wanted;
    if (wanted) this.source.start((text, final) => this.onText(text, final));
    else this.source.stop();
  }

  private onText(text: string, final: boolean): void {
    if (!final) return this.sink.heard(text);
    if (text.trim() !== "") this.sink.submit(text.trim());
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
