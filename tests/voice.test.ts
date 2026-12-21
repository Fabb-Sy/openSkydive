import { describe, expect, it } from "vitest";
import { initialState, reduce, type OverlayInput, type OverlayState } from "../src/core/overlayState";
import { Controller } from "../src/ui/controller";
import { createView } from "../src/ui/view";
import { NO_KEY_LABELS } from "../src/core/shortcuts";
import type { AgentCommand, AgentEvent } from "../src/core/protocol";
import { speechSourceFor, tooShortToRun, VoiceLink, type SpeechSource } from "../src/ui/voice";

class FakeSpeech implements SpeechSource {
  listening = false;
  starts = 0;
  onText: ((text: string, final: boolean) => void) | null = null;
  readonly available: boolean;
  constructor(available = true) {
    this.available = available;
  }
  start(onText: (text: string, final: boolean) => void): void {
    this.listening = true;
    this.starts++;
    this.onText = onText;
  }
  stop(): void {
    this.listening = false;
    this.onText = null;
  }
  say(text: string, final: boolean): void {
    this.onText?.(text, final);
  }
}

const state = (inputs: OverlayInput[]): OverlayState => inputs.reduce(reduce, initialState());
const prompt = state([{ type: "ui/open" }]);
const promptMicOff = state([{ type: "ui/open" }, { type: "ui/toggleMic" }]);

function link(source = new FakeSpeech()) {
  const heard: string[] = [];
  const submitted: string[] = [];
  const held: string[] = [];
  const voice = new VoiceLink(source, {
    heard: (text) => heard.push(text),
    submit: (text) => submitted.push(text),
    held: (text) => held.push(text),
  });
  return { source, voice, heard, submitted, held };
}

describe("VoiceLink", () => {
  it("listens while the prompt is open and the mic is on", () => {
    const { source, voice } = link();
    voice.update(prompt);
    expect(source.listening).toBe(true);
  });

  it("releases local dictation while cloud voice owns the microphone", () => {
    const { source, voice } = link();
    voice.update(prompt);
    voice.update({ ...prompt, liveVoice: { ...prompt.liveVoice, on: true } });
    expect(source.listening).toBe(false);
    voice.update(prompt);
    expect(source.listening).toBe(true);
  });

  it("stops local dictation before GPT-Live acknowledges the request and ignores late transcripts", () => {
    const { source, voice, submitted, heard } = link();
    voice.update(prompt);
    const delayed = source.onText!;
    const opening = reduce(prompt, { type: "ui/openingVoice", provider: "gpt-live" });
    voice.update(opening);
    delayed("Open Mail", true);
    expect(submitted).toEqual([]);
    expect(source.listening).toBe(false);
    voice.update(reduce(opening, { type: "ui/openingVoice", provider: null }));
    delayed("Old draft", false);
    delayed("Delete the draft", true);
    source.say("Open Notes", true);
    expect(heard).toEqual([]);
    expect(submitted).toEqual(["Open Notes"]);
  });

  it.each(["gemini", "qwen"] as const)("keeps local dictation until %s confirms", (provider) => {
    const { source, voice } = link();
    voice.update(prompt);
    voice.update(reduce(prompt, { type: "ui/openingVoice", provider }));
    expect(source.listening).toBe(true);
  });

  it("does not listen with the mic off", () => {
    const { source, voice } = link();
    voice.update(promptMicOff);
    expect(source.listening).toBe(false);
  });

  it("stops listening when the prompt closes", () => {
    const { source, voice } = link();
    voice.update(prompt);
    voice.update(initialState());
    expect(source.listening).toBe(false);
  });

  it("starts only once while the prompt stays open", () => {
    const { source, voice } = link();
    voice.update(prompt);
    voice.update(reduce(prompt, { type: "heard", task: "", text: "exp", final: false }));
    expect(source.starts).toBe(1);
  });

  it("shows words as they are heard", () => {
    const { source, voice, heard } = link();
    voice.update(prompt);
    source.say("export this", false);
    expect(heard).toEqual(["export this"]);
  });

  it("runs what was said once the sentence is finished", () => {
    const { source, voice, submitted } = link();
    voice.update(prompt);
    source.say("export this report", true);
    expect(submitted).toEqual(["export this report"]);
  });

  it("ignores a finished sentence that is only silence", () => {
    const { source, voice, submitted } = link();
    voice.update(prompt);
    source.say("   ", true);
    expect(submitted).toEqual([]);
  });

  it("does not run a new task that is a single word: it stays in the entry, with a note, to run or change", () => {
    // Seen on a Mac whose recognizer was Chinese: an English task sentence came out as "英语" and ran as the task.
    const { source, voice, submitted, heard, held } = link();
    voice.update(prompt);
    source.say("英语。", true);
    expect(submitted).toEqual([]);
    expect(heard).toEqual(["英语。"]);
    expect(held).toEqual(["英语。"]);
    expect(voice.held).toContain("\u201c英语。\u201d");
    // The next sentence is taken as usual, and the note goes.
    source.say("export this report", true);
    expect(submitted).toEqual(["export this report"]);
    expect(voice.held).toBeNull();
  });

  it("lets the note go when the prompt closes", () => {
    const { source, voice } = link();
    voice.update(prompt);
    source.say("Stop", true);
    expect(voice.held).not.toBeNull();
    voice.update(initialState());
    expect(voice.held).toBeNull();
  });

  it("does nothing when speech is not available", () => {
    const { source, voice } = link(new FakeSpeech(false));
    voice.update(prompt);
    expect(source.listening).toBe(false);
    expect(voice.available).toBe(false);
  });
});

describe("tooShortToRun", () => {
  it("holds one word, or two characters or fewer of Chinese, Japanese or Korean", () => {
    for (const text of ["英语", "英语。", "Stop", "  export. ", "关机", "はい", "네"]) expect([text, tooShortToRun(text)]).toEqual([text, true]);
  });

  it("runs two words or more, or three characters or more", () => {
    for (const text of ["Open Safari", "下一步", "打开QQ", "打开备忘录。", "open notes", "メールを開く"]) {
      expect([text, tooShortToRun(text)]).toEqual([text, false]);
    }
  });
});

describe("WebSpeechSource", () => {
  it("is unavailable where the web view has no speech recognition", async () => {
    const { WebSpeechSource } = await import("../src/ui/voice");
    expect(new WebSpeechSource({}).available).toBe(false);
  });

  it("joins the results into one line and reports when it is final", async () => {
    const { WebSpeechSource } = await import("../src/ui/voice");
    let instance: { onresult: (e: unknown) => void } | null = null;
    class Recognition {
      continuous = true;
      interimResults = false;
      lang = "";
      onresult: ((e: unknown) => void) | null = null;
      onend = null;
      constructor() {
        instance = this as never;
      }
      start() {}
      stop() {}
    }
    const source = new WebSpeechSource({ webkitSpeechRecognition: Recognition });
    const seen: [string, boolean][] = [];
    source.start((text, final) => seen.push([text, final]));
    const results = [{ isFinal: false, 0: { transcript: "export " } }, { isFinal: true, 0: { transcript: "this" } }];
    (instance as unknown as { onresult: (e: unknown) => void }).onresult({ resultIndex: 0, results });
    expect(seen).toEqual([["export this", true]]);
  });
});

class FakeShell {
  calls: [string, Record<string, unknown> | undefined][] = [];
  handlers = new Map<string, (payload: unknown) => void>();
  status: unknown = { available: true, reason: null };
  invoke(command: string, args?: Record<string, unknown>): Promise<unknown> {
    this.calls.push([command, args]);
    return Promise.resolve(command === "voice_status" ? this.status : null);
  }
  listen(event: string, handler: (payload: unknown) => void): () => void {
    this.handlers.set(event, handler);
    return () => this.handlers.delete(event);
  }
  emit(event: string, payload: unknown): void {
    this.handlers.get(event)?.(payload);
  }
}

describe("Windows local dictation during a task", () => {
  async function running() {
    const shell = new FakeShell();
    const source = await speechSourceFor("windows", shell, "id");
    const sent: AgentCommand[] = [];
    let deliver!: (event: AgentEvent) => void;
    const root = document.createElement("main");
    const voice = new VoiceLink(source, {
      heard: (text) => controller.hear(text),
      submit: (text) => controller.handle({ type: "submit", text }),
      stop: () => controller.handle({ type: "stop" }),
    });
    const show = createView(root, () => {}, () => NO_KEY_LABELS, voice);
    const controller = new Controller({
      transport: {
        send: (command) => sent.push(command),
        onEvent: (listen) => { deliver = listen; return () => {}; },
      },
      render: (state) => { voice.update(state); show(state); },
      clock: () => 0,
      newTaskId: () => "t1",
      openPane: () => {},
    });
    controller.handle({ type: "open" });
    controller.handle({ type: "submit", text: "Open Notes" });
    const say = (text: string, final = true) => shell.emit("voice-text", { text, final });
    return { shell, voice, root, controller, sent, deliver, say };
  }

  it("keeps the same listener and mic dot, steering only on a complete sentence", async () => {
    const { shell, root, controller, sent, say, deliver } = await running();
    try {
      deliver({ type: "step", task: "t1", n: 1, title: "Writing", dry: false });
      expect(shell.calls.map(([name]) => name)).toEqual(["voice_status", "voice_start"]);
      expect(root.querySelector(".dot")?.getAttribute("title")).toBe("Microphone on");
      controller.toggle();
      expect(root.querySelector(".dot")?.getAttribute("title")).toBe("Microphone on");
      say("stop", false);
      expect(sent).toHaveLength(1);
      say("jangan berhenti sebelum selesai");
      expect(sent[1]).toMatchObject({ type: "follow_up", task: "t1", steer: true, text: "jangan berhenti sebelum selesai" });
      deliver({ type: "done", task: "t1", summary: "Written", steps: 1 });
      expect(shell.calls.at(-1)?.[0]).toBe("voice_stop");
    } finally { controller.dispose(); }
  });

  it.each(["STOP!", "Berhenti.", "Stop,  dulu!", "batal", "Cancel?"])("stops on %s alone", async (word) => {
    const { controller, sent, say, voice } = await running();
    try {
      say(word);
      expect(sent.slice(1)).toEqual([{ type: "stop", task: "t1" }]);
      expect(voice.listening).toBe(false);
    } finally { controller.dispose(); }
  });

  it("rejects late speech throughout an approval and only listens again after a manual answer", async () => {
    const { shell, controller, sent, deliver, say, voice } = await running();
    try {
      const pending = shell.handlers.get("voice-text")!;
      deliver({ type: "confirm", task: "t1", id: "c1", question: "Send?", allow: "Send" });
      expect(voice.listening).toBe(false);
      say("Yes");
      deliver({ type: "paused", task: "t1", reason: "Paused", resumable: true });
      expect(voice.listening).toBe(false);
      deliver({ type: "resumed", task: "t1" });
      expect(voice.listening).toBe(false);
      pending({ text: "stop", final: true });
      expect(sent).toHaveLength(1);
      controller.handle({ type: "answer", allow: false });
      expect(voice.listening).toBe(true);
      pending({ text: "stop", final: true });
      expect(sent).toHaveLength(2);
      controller.handle({ type: "toggleMic" });
      expect(voice.listening).toBe(false);
    } finally { controller.dispose(); }
  });

  it("keeps other recognizers prompt-only", () => {
    const { voice, source } = link();
    voice.update(prompt);
    voice.update(reduce(prompt, { type: "ui/submit", task: "t1", text: "Open Notes", at: 0 }));
    expect(source.listening).toBe(false);
  });
});

describe("NativeSpeechSource", () => {
  it("asks the app to listen in the bar's language and passes on what it hears", async () => {
    const { NativeSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    const source = new NativeSpeechSource(shell, { available: true, reason: null }, "zh-CN");
    const seen: [string, boolean][] = [];
    source.start((text, final) => seen.push([text, final]));
    shell.emit("voice-text", { text: "打开备忘录", final: false });
    shell.emit("voice-text", { text: "打开备忘录。", final: true });
    expect(shell.calls).toEqual([["voice_start", { locale: "zh-CN" }]]);
    expect(seen).toEqual([["打开备忘录", false], ["打开备忘录。", true]]);
  });

  it("stops the app listening and hears nothing after", async () => {
    const { NativeSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    const source = new NativeSpeechSource(shell, { available: true, reason: null }, "en-US");
    const seen: string[] = [];
    source.start((text) => seen.push(text));
    source.stop();
    shell.emit("voice-text", { text: "late", final: true });
    expect(shell.calls.map(([command]) => command)).toEqual(["voice_start", "voice_stop"]);
    expect(seen).toEqual([]);
    source.stop();
    expect(shell.calls).toHaveLength(2);
  });

  it("after a lasting stop, turns voice off, says why and tells the bar", async () => {
    const { NativeSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    const source = new NativeSpeechSource(shell, { available: true, reason: null }, "zh-CN");
    const ended: string[] = [];
    const voice = new VoiceLink(source, { heard: () => {}, submit: () => {}, ended: (why) => ended.push(why) });
    voice.update(prompt);
    const why = "Dictation is off on this Mac. Turn it on in System Settings → Keyboard → Dictation, then reopen openSkydive. You can type instead.";
    shell.emit("voice-ended", { reason: why, kind: "lasting" });
    expect(ended).toEqual([why]);
    expect([source.available, source.reason, source.stopped]).toEqual([false, why, why]);
    expect(shell.calls.map(([command]) => command)).toEqual(["voice_start", "voice_stop"]);
    voice.update(promptMicOff);
    voice.update(prompt);
    expect(shell.calls.map(([command]) => command)).toEqual(["voice_start", "voice_stop"]);
  });

  it("after a passing stop, keeps the mic, says why, and tries again only when asked", async () => {
    const { NativeSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    const source = new NativeSpeechSource(shell, { available: true, reason: null }, "en-US");
    const ended: string[] = [];
    const voice = new VoiceLink(source, { heard: () => {}, submit: () => {}, ended: (why) => ended.push(why) });
    const commands = (): string[] => shell.calls.map(([command]) => command);
    voice.update(prompt);
    const why = "No microphone was found. Turn the mic off and on, or reopen the bar, to try again. You can type instead.";
    shell.emit("voice-ended", { reason: why, kind: "passing" });
    expect(ended).toEqual([why]);
    expect([source.available, source.reason, source.stopped]).toEqual([true, null, why]);
    // Redrawing the same prompt does not start again by itself.
    voice.update(prompt);
    expect(commands()).toEqual(["voice_start", "voice_stop"]);
    // Turning the mic off and on asks the app again, which checks the microphone afresh.
    voice.update(promptMicOff);
    voice.update(prompt);
    expect(commands()).toEqual(["voice_start", "voice_stop", "voice_start"]);
    expect(source.stopped).toBeNull();
    const heard: string[] = [];
    source.start((text) => heard.push(text));
    shell.emit("voice-text", { text: "open notes", final: true });
    expect(heard).toEqual(["open notes"]);
  });

  it("takes a stop without a known kind as lasting", async () => {
    const { NativeSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    const source = new NativeSpeechSource(shell, { available: true, reason: null }, "en-US");
    source.start(() => {});
    shell.emit("voice-ended", { reason: "Something else." });
    expect([source.available, source.reason]).toEqual([false, "Something else."]);
  });

  it("finishes a spoken sentence into the task entry through VoiceLink", async () => {
    const { NativeSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    const { voice, submitted } = link(new NativeSpeechSource(shell, { available: true, reason: null }, "en-US") as never);
    voice.update(prompt);
    shell.emit("voice-text", { text: "open notes", final: true });
    expect(submitted).toEqual(["open notes"]);
  });
});

describe("speechSourceFor", () => {
  it("uses the app's own listener on macOS and says why it is off", async () => {
    const { speechSourceFor, NativeSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    shell.status = { available: false, reason: "Speech recognition for xx does not run on this Mac." };
    const source = await speechSourceFor("mac", shell, "xx");
    expect(source).toBeInstanceOf(NativeSpeechSource);
    expect(source.available).toBe(false);
    expect(source.reason).toBe("Speech recognition for xx does not run on this Mac.");
    expect(shell.calls).toEqual([["voice_status", { locale: "xx" }]]);
  });

  it("uses local Whisper on Windows when its model is there, else the webview's recognition", async () => {
    const { speechSourceFor, NativeSpeechSource, WebSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    shell.status = { available: true, reason: null };
    expect(await speechSourceFor("windows", shell, "id-ID")).toBeInstanceOf(NativeSpeechSource);
    shell.status = { available: false, reason: "Voice needs a Whisper model on this computer." };
    expect(await speechSourceFor("windows", shell, "id-ID")).toBeInstanceOf(WebSpeechSource);
    expect(shell.calls).toEqual([
      ["voice_status", { locale: "id-ID" }],
      ["voice_status", { locale: "id-ID" }],
    ]);
  });

  it("keeps the webview's recognition on Linux", async () => {
    const { speechSourceFor, WebSpeechSource } = await import("../src/ui/voice");
    const shell = new FakeShell();
    expect(await speechSourceFor("linux", shell, "en-US")).toBeInstanceOf(WebSpeechSource);
    expect(shell.calls).toEqual([]);
  });
});
