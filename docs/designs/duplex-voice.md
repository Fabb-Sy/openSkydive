# Duplex voice for openSkydive

*   **Author:** kai (drafted with Claude Fable 5.2)
*   **Status:** Proposed
*   **Date:** 2026-12-19

--------------------------------------------------------------------------------

## Overview

openSkydive listens to the microphone only while the bar is open in `prompt`, and it has no speech output. A
person who sees the agent do the wrong thing must open the bar and type, press Esc Esc, or move the mouse.

Terms are defined in Background, "Terms from the app", and in Technical Plan, "Terms of this design". M1 to M5
are the speech-model criteria in "Model selection". S0 to S6 are the build steps in the Detailed
Implementation Plan; S0 is spikes with no PR, and S1 to S6 are each one PR, except S2, which is three (S2a,
S2b, S2c).

This design adds duplex voice. "Duplex" means four things in this document:

1.  With the "Listen during tasks" switch on, the microphone is open in every phase of a task, including while
    the agent thinks and acts.
2.  With Cloud voice on, a new utterance that starts during a task stops the agent's next step from starting
    within 150 ms of speech start (target). No model takes part in that listen hold. When the utterance ends,
    the speech model answers with zero or more intents (`stop`, `pause`, `resume`, `steer`, `start_task`,
    `read_result`; see Terms of this design), and the agent acts on them. An "utterance" is speech with no
    silence longer than 700 ms.
3.  With "Speak replies" on, the app speaks its replies, and it stops speaking when the person starts to
    speak.
4.  With the "Start while I speak" switch on, the agent starts on the first clause of an utterance while the
    person is still speaking. For "open Mail and archive the newsletters", Mail opens during the second half
    of the sentence. The speech model decides whether the first clause is enough to act on. It waits for the
    end of the utterance when the clause is ambiguous. The rest of that utterance does not hold the agent.

The feature is checked against a reference video: a 10 min 37 s phone recording of another voice agent that
controls a Mac from Mandarin speech (`edda6bbeda10aceb6260befb54c8f926.mp4`, held by the owner and not
committed, because it contains other people's voices). The video is the behaviour target. It contains no
earlier openSkydive result to compare against. Its timeline is in the appendix "Reference video timeline".

## Background

### PR 171: what this design builds on

[PR 171](https://github.com/ThinkFlowLab/openSkydive/pull/171) (branch `claude/live-port`, open, off by
default) adds:

*   `LiveBackend`, an interface for a cloud speech model, and a Gemini Live backend (`gemini-4-live`);
*   `LiveVoice`, the rules: which model replies may change a task, the **cost cap** (5 USD in any rolling
    hour), and closing the connection after 60 s of silence;
*   `VoiceHands`, the set of callbacks through which `LiveVoice` may pause, resume, stop or steer a task;
*   the **Cloud voice** switch in the panel, and the `voice_request` event that submits a spoken task as typed
    text.

PR 171 has no microphone, no speaker and no speech detector. Speech reaches it only from WAV recordings
(`qa/replay/live_voice.py`). In this design Ears is the first live source of speech for `LiveVoice`.

### The SGLive v3 evaluation

These facts come from the owner's evaluation of SGLive, a candidate next agent that this document calls "v3".
The evaluation is in an open pull request on the owner's fork. It is not linked here; the owner shares it with
reviewers on request.

*   requirements R1 to R5;
*   one model call with the current agent takes about 0.8 s (an estimate from that evaluation);
*   a pilot of three v3 candidates, named V-D, V-E and V-F here so that they are not confused with this
    document's Alternatives. V-D gives the speech model action tools. V-E gives it a point tool plus a local
    click model. V-F runs a local model behind the same interface. In the pilot, V-D failed the form task and
    needed 10 to 15 model replies per run, and V-F failed all three tasks;
*   PR 171's replay run on a recording of the Mandarin for "stop a moment", which the model transcribed as a
    different phrase without making a pause call. The same run measured 0.5 to 1.2 s to the model's tool call;
    it did not record whether it timed from the last voiced frame or from a detector's speech end.

This document does not repeat the pilot or that run. Their numbers are as that evaluation reports them.

### Terms from the app

*   **Mic switch**: the existing switch that turns on the microphone and the on-device recogniser for the
    entry. It is on after install (`src-tauri/src/settings.rs:80`).
*   **Listen during tasks**: a new switch, off after install, that keeps the microphone on while a task runs.
    Every voice behaviour during a task in this design needs it.
*   **Cloud voice**: PR 171's panel switch that connects the speech model.
*   **Private mode**: the setting that limits the agent to one app the person picks (`scope.py`). It turns
    Cloud voice off.
*   **Bar**: the overlay window. Its small one-line form at the top of the screen is the **pill**; the larger
    form is the **panel**.
*   **Entry**: the bar's text field. The recogniser's `entry` mode writes into it.
*   **The shortcut**: the key combination that opens or closes the bar, set in Settings (`toggle`,
    `src/core/shortcutRouter.ts:17`).
*   **Pause key**: the key combination that pauses or resumes a task, set in Settings as "Pause or resume"
    (`src/core/shortcutRouter.ts:19`).
*   **Jiuwen agent**: the agent in `bridge/openskydive_bridge/jiuwen_agent.py`, built on the openJiuwen 0.1.21
    Python package.
*   **The owner**: the maintainer who decides this design. D1 and D2 are the two decisions the owner made
    while this design was drafted (Technical Plan).
*   **`ponytail:` comment**: a code comment that names a deliberate simplification, its limit and its upgrade
    path.

## The Problem

Numbered facts, each with its evidence.

1.  **A spoken instruction during a task is not heard.** `src/ui/voice.ts:80` starts the speech source only
    when `state.phase === "prompt"`. In the video at 1:20 the speaker says the Mandarin for "stop a moment,
    look at this" while the agent clicks through a page, and the agent stops. openSkydive drops the same
    sentence.
2.  **A correction waits for work that is already wrong.** `bridge/openskydive_bridge/steering.py:6` states
    that a new instruction is read at the next model call, after the tool call in flight ends. The time from a
    correction to the corrected action is: the rest of the current model call, plus the tool call it asks for,
    plus a new model call, plus the new action. Three corrections in a row cost three discarded model calls.
3.  **The app cannot speak.** A search of `src`, `src-tauri` and `bridge` for `AVSpeechSynthesizer`,
    `speechSynthesis` and `AVAudioPlayer` returns no match. In the video at 2:10 the speaker asks the agent to
    read its conclusion aloud. The reference product also failed this request.
4.  **A model alone does not hear "stop" every time.** PR 171 ran the speech model on a recording of the
    Mandarin for "stop a moment". The model transcribed it as a different phrase ("a bit lighter") and made no
    pause call. Source: the SGLive v3 evaluation (Background).
5.  **The listening language follows the macOS language.** `src/main.ts:48` and `src/main.ts:148` pass
    `navigator.language` to the speech source, and Settings has no language choice. A Mac set to English that
    hears Mandarin produces wrong English text. A Mandarin "stop" on an English Mac is not matched, because
    the stop-word match reads the same recogniser.
6.  **The agent starts only after the whole sentence.** A request with two parts, such as "open Mail and
    archive the newsletters", waits for the end of the sentence and then for one model call before the first
    click. The model call is about 0.8 s (SGLive v3 evaluation). Nothing has measured the total.
7.  **A pause from the mouse, keyboard or Pause button is lost while the person speaks.** PR 171's hold while
    the person speaks is an arbiter pause (`voice_soft_hold`, `Action.PAUSE`). While it is in force,
    `Arbiter.signal` refuses every other pause (`bridge/openskydive_bridge/arbiter.py:121`), and the end of
    the utterance releases it with a resume. A mouse touch (`hands_off.py`), the Pause button or a spoken
    pause during speech is dropped, and the agent goes on after the sentence. The same pause also cancels the
    input call under way and resets the driver (`arbiter.py:18`, `code_loop.py:386`).

### Requirements

Requirements R1 to R5 come from the SGLive v3 evaluation. R6, R7 and R9 come from the owner. R8 answers
Problem 7:

| ID | Requirement | Problem it answers |
| --- | --- | --- |
| R1 | A mid-task correction takes effect without waiting for the model call and tool call in flight. | 2 |
| R2 | Several corrections in one spoken turn cost at most one discarded model call. | 2 |
| R3 | A typed instruction is accepted while the agent thinks, acts or is paused. | 2 |
| R4 | The microphone listens in every phase except `idle` when "Listen during tasks" is on. | 1 |
| R5 | "Stop", "pause", "wait" and "hold on" in the listening language (English or Mandarin) pause the agent in 20 of 20 replays through the real on-device recogniser (S6 item 1). | 1, 4 |
| R6 | A request can start while the person is still speaking, when the words so far are enough to act on. The person can turn this off. | 6 |
| R7 | The person can choose the listening language, independently of the macOS language. | 5 |
| R8 | Listening never cancels an input call, and never drops a pause from any other source. | 7 |
| R9 | The app can read a task's conclusion aloud, and stops when the person speaks. | 3 |

## Goals

Each goal has a pass condition that a test can check. Times named "target" are design goals and have no
measurement yet. Step S6 of the Detailed Implementation Plan measures them. G4 is measured from the last
voiced frame of the clip (the manifest's speech end), and so includes Ears' 700 ms wait before it reports
speech end. M1 and the 5 s timer start when Ears reports speech end, 700 ms after the last voiced frame. G2's
and G6's targets are measured from the manifest's speech start.

1.  **G1, listen in every phase (R4).** With "Listen during tasks" on, the microphone runs in every phase
    except `idle`: `prompt`, `thinking`, `working`, `guiding`, `paused`, `confirm`, `undone`, `done` and
    `failed`. Pass, Cloud voice off: the voice module reports the recogniser running in `task` mode during
    `working` and in `entry` mode during `done`. Pass, Cloud voice on: a recorded clip played during `working`
    and during `done` produces a speech-start event in the bridge.
2.  **G2, hold the next step on a new utterance (R1, R8).** With Cloud voice on, when a task is running and a
    new utterance starts, the agent starts no new step until the chain that the utterance belongs to resolves
    ("Turn handling"), or until 5 s after speech end if no reply comes; each release by that timeout is logged
    as `listen_timeout`. An input call already under way finishes. A step that the model chose before the
    utterance and that has not started yet is not run if the utterance ends in a steer (G4). The utterance
    that started the task under G11, an utterance under the quiet guard, and the rest of a hold window after
    the 60 s cap are exempt. With Cloud voice off nothing is held, and the stop-word match is the only reflex.
    Target: the hold is set within 150 ms of the manifest's speech start, of which up to 100 ms is Ears and 50
    ms is the stdin line and `listen()`. Pass: in a replay with a clip that starts between two steps, the
    count of input events between speech start and the resolved intent is zero.
3.  **G3, stop words work without a model (R5).** A local match on a short word list in the listening language
    pauses the task. A stop word counts only at the start of an utterance (Terms of this design), so that a 停
    in the middle of room talk does not pause. A false match costs the person one resume: a spoken "go on"
    with Cloud voice on, or the Resume button or the pause key with Cloud voice off. In `act` mode with no
    confirmation open and the Settings switch "pause on input" on (its default), if the person touches the
    mouse or keyboard during the pause, including typing in the bar, the pause becomes a hand pause and only
    the Resume button or the pause key resumes it ("Who may act by voice in each phase", item 1). With Cloud
    voice off the bar shows "Paused: heard 'stop'. Press Resume to go on." Pass: with the listening language
    set to each of English and Mandarin, each stop clip in that language pauses the task in 20 of 20 replays
    of the Rust stop-word matcher test (Automatic tests) and in the recogniser run of S6 item 1. A stop word
    in the other language is caught only by the speech model, and only with Cloud voice on.
4.  **G4, a correction preempts (R1, R2).** A spoken or typed correction cancels the model call in flight and
    starts one new call with the instruction. Target: the corrected action lands within 3.2 s of the last
    voiced frame (0.7 s for Ears to report speech end, at most 1.5 s at p95 to the reply's `turn_done` as
    criterion M1, about 0.8 s for a new model call, then the action). Two cases: A, a model call is in flight
    when the steer arrives; B, a step is already chosen and waiting at `admit`. A spoken correction is
    expected to take case B, because a sentence longer than about 0.8 s outlasts one model call. Pass, case A:
    one cancelled call and one new call. Pass, case B: the old step sends zero input events, and one new call
    starts. Pass, both cases: one reply with three `steer` calls gives one new call.
5.  **G5, typed follow-up in every running phase (R3).** G5 covers `thinking`, `working` and `paused`; in
    `guiding`, `confirm` and `undone` the entry keeps today's behaviour. Pass: a test submits text in
    `thinking`, `working` and `paused`, and the bridge receives one new instruction each time.
6.  **G6, spoken replies with barge-in (R9).** With the panel switch "Speak replies" on (off after install and
    after each restart; it needs "Listen during tasks" and is greyed out without it), the app plays reply
    audio and reads a conclusion aloud on request, and playback stops when the person speaks. Target: playback
    stops within 200 ms of speech start. Pass: the request at video 2:10 ("read your conclusion aloud")
    produces audio, and a clip played over it cuts the audio.
7.  **G7, background talk starts nothing (video 3:45, R8).** Pass: a synthesized 90 s two-voice Mandarin
    conversation is played during a task, in `paused` after a Pause button press, and in `done`. It contains
    停, 不停, 停车 and 等一下 mid-sentence, plus four sentences that begin with 等一下 or 不停 and are marked `expect:
    pause` (Test audio). Across the run no task starts, no `steer` is sent, nothing resumes and no reply audio
    plays. Each `expect: pause` sentence pauses the task once, which cancels the input call under way and
    resets the driver. Nothing else pauses, cancels an input call or resets the driver. The video's own
    passage at 3:45 to 5:08 is the human case H7.
8.  **G8, the video's voice requests pass (video rows 5, 7, 9, 10).** Each request in the video that depends
    on duplex voice has a repeatable test that passes. These are four of the fifteen timeline rows:
    interruption at 1:20, speech output at 2:10, redirect at 3:06, ignoring crosstalk at 3:45. The Test plan
    in the Technical Plan names the tests for each row.
9.  **G9, safety behaviour is unchanged (R8).** `gate.py`, `hands_off.py` and `scope.py` have no diff, and
    their tests pass unmodified. `arbiter.py` has exactly three changes, and the NFR and the Verification Plan
    refer to this list: (1) the listen hold, with `_not_listening`, `listen()`, `unlisten()`, `listening`,
    `admit` waiting on both events and counting its waiters, `admit_free()` and `begin()` setting
    `_not_listening`; (2) the `plan_epoch` counter; (3) `VOICE_PRIORITY` (35) for voice pauses and resumes,
    `voice_pause(reason)`, the `voice` field on `paused`, and a stronger pause replacing a weaker one in
    `Arbiter.signal` ("Who may act by voice in each phase", item 1). PR 171's `voice_soft_hold` and
    `VOICE_SOFT` are removed from `arbiter.py`. None of the three changes clears a pause or refuses one that
    is accepted today. Pass: a new test sends each pause source (pause button, `user_input` from
    `hands_off.py`, `voice_pause`, a stop word) and `stop` during a listen hold, and each one takes effect and
    stays after the hold ends.
10. **G10, off by default, with the audio destination named (AGENTS.md, "Name what leaves the computer").**
    "Listen during tasks", Cloud voice, "Speak replies" and "Start while I speak" are off after install. Cloud
    voice, "Speak replies" and "Start while I speak" are panel switches and are not stored, as PR 171's Cloud
    voice switch is not; they are off after each restart. The README section "What leaves your computer" names
    the audio destination, and Private mode sends no audio.
11. **G11, early start, switchable (R6).** A panel switch "Start while I speak", next to Cloud voice, is off
    after install. With it on, the speech model receives the utterance so far at checkpoints and answers
    `start_task` or `not_yet`. Pass, switch on: a clip of "open Mail and archive the newsletters" produces the
    first input event before the clip ends, and the run archives the newsletters. Pass, ambiguous clause: a
    clip of "open the file that I sent Bob" produces no input event before the clip ends. Pass, switch off:
    neither clip produces an input event before it ends.
12. **G12, one listening language (R7).** Settings has "Listening language" with three choices: follow macOS
    (the default), English, and Mandarin Chinese. The on-device recogniser and the stop-word list use it. Stop
    words exist for English and Mandarin only. When "follow macOS" gives another language, the recogniser uses
    it, stop words are off, and Settings says "Stop words work in English and Mandarin". Pass: on a Mac in
    English with the setting on Mandarin, the Mandarin stop clips pause the task.
13. **G13, one sentence starts one task (owner).** Pass: one utterance in `prompt` produces exactly one
    `start` command, with Cloud voice on and with it off. Voice starts a task only in `prompt`, after the
    person opened the bar.

## Non-Goals

1.  **Further agent speed improvements.** Three are known and out of scope: one model that hears speech and
    chooses the clicks in the same stream, a local click model that removes a cloud call from each step, and a
    faster planner model. The existing Jiuwen agent stays the only component that chooses input events, and
    each step still costs one model call (about 0.8 s, SGLive v3 evaluation).
2.  **Agent task skill.** Eleven of the fifteen video rows test finding a file, system volume, typing a long
    prompt into another app, and watching other agents. This design does not change how the agent does those
    tasks, and it does not promise that they pass.
3.  **A wake word.** The microphone is open only while the mic switch is on and the bar is not `idle`.
4.  **Voice on Linux and Windows.** The first version is macOS only, where `src-tauri/src/voice/macos.rs`
    already produces frames.
5.  **A local replacement for the cloud speech model.** A local model can be added later as another class
    behind PR 171's `LiveBackend` interface. This design builds none. Cloud candidates are covered by "Model
    selection".
6.  **A voice answer to a confirmation.** "Yes, allow" by voice is refused. The person clicks or types.

## Open Questions

1.  **Can openJiuwen 0.1.21 cancel a model call and re-invoke with the history intact?** G4 depends on it.
    `jiuwen_agent.py` calls `abort()` for stop only. Not verified; S0 spike 1 checks it.
2.  **How late is the on-device recogniser on a one-word command?** G3 depends on it. Not measured; S0 spike 3
    measures it.
3.  **Does echo cancellation remove the app's own speech from a Mac's built-in speakers?** G6 depends on it.
    Without it the app's reply triggers its own barge-in. Not measured. The fallback is in "Spoken replies and
    barge-in", item 8. S0 spike 4 also measures how much voice processing lowers other apps' audio.
4.  **Can the speech model answer before the utterance ends?** G11 depends on it. PR 171 takes a tool call
    only in the reply to a finished spoken turn. No current documentation for `gemini-4-live` was found. S0
    spike 2 measures it.
5.  **How long does room talk hold the agent?** The listen hold stops the next step while anyone speaks. In
    the reference video other people talk in several passages, the longest 83 s (3:45 to 5:08). The run log
    records the held time per utterance (CUJ 6). The `ponytail:` note on Ears names the upgrade, which is
    built if the agent is held for more than 20% of the CUJ 6 passage.
6.  **Which speech model meets the criteria in "Model selection"?** Only Gemini has been run, once. Gemini and
    OpenAI may not be reachable from mainland China, where a colleague tests. Not measured.
7.  **Does the speech model send exactly one end marker for each reply, cut or not, including a reply cut
    before its first event and a checkpoint reply, before any event of the next reply?** "Turn handling"
    attributes events to replies by that order. Not verified; S0 spike 5 checks it.

## Critical User Journeys (CUJs)

Every CUJ with a running task assumes "Listen during tasks" is on (G1).

### CUJ 1: Interrupt a running task by voice (video 1:20)

*   **Given**: Cloud voice is on. A task is running and the bar is a pill.
*   **When**: The person says "stop a moment, look at this" without touching the Mac.
*   **Then**: No new step starts later than 150 ms after speech start. The stop word at the start of the
    utterance pauses the task. The bar shows "Paused: heard '停'". "Go on" resumes the task at the step it was
    on. If the person moves the mouse to point at something while the agent runs in `act` mode, the pause
    becomes a hand pause, "go on" is refused, and the bar asks for Resume.

### CUJ 2: Redirect a running task by voice (video 3:06)

*   **Given**: Cloud voice is on. The agent is editing a file in VS Code.
*   **When**: The person says "use Antigravity for this, not VS Code".
*   **Then**: No new step starts while the person speaks. The model call in flight is cancelled, or a step it
    already chose is not run. One new model call starts with the instruction. The agent leaves VS Code without
    finishing the edit. If no reply comes within 5 s of speech end, the hold ends and the step runs; the run
    log records `listen_timeout`.

### CUJ 3: Start while speaking

*   **Given**: Cloud voice and "Start while I speak" are on. No task is running.
*   **When**: The person says "open Mail and archive the newsletters" as one utterance (no pause longer than
    700 ms).
*   **Then**: Mail opens before the sentence ends. The second half arrives as a follow-up to the same task.
    The task ends with the newsletters archived.

### CUJ 4: Ambiguous first clause

*   **Given**: The same switches as CUJ 3.
*   **When**: The person says "open the file that I sent Bob".
*   **Then**: Nothing is clicked while the person speaks. The task starts after the sentence ends, with the
    whole sentence as the request.

### CUJ 5: Spoken reply and barge-in (video 2:10)

*   **Given**: Cloud voice and "Speak replies" are on. A task has ended with a written conclusion, and the bar
    is in `done`.
*   **When**: The person says "read your conclusion aloud", then speaks again during the reply.
*   **Then**: The app reads the conclusion aloud with the Mac's own voice in the listening language. Playback
    stops within 200 ms of the person's speech. The app's own speech does not hold the agent or start a task.

### CUJ 6: Room talk (video 3:45 to 5:08)

*   **Given**: Cloud voice is on. A task is running, is paused by the person, or has ended in `done`. Other
    people talk near the Mac.
*   **When**: Nobody addresses the agent for 83 s.
*   **Then**: No task starts and no task is redirected or resumed. Talk that begins with a stop word pauses
    the task (G3), which cancels the input call under way and costs one resume; nothing else cancels an input
    call. The time the agent spent held is recorded in the run log, and it is at most 60 s at a time.

### CUJ 7: Typed follow-up during a task

*   **Given**: A task is running. The mic switch and Cloud voice are each on or off.
*   **When**: The person presses the shortcut, types an instruction and presses Return.
*   **Then**: The same task continues with the instruction. The preemption rule of CUJ 2 applies. In `paused`,
    the instruction does not resume the task; the agent acts on it after the person resumes ("A step chosen
    before a correction"). In `act` mode, pressing the shortcut and typing during a voice pause make it a hand
    pause, which only the Resume button or the pause key ends.

## Technical Plan (Architecture)

### Terms of this design

The app's own terms are in Background, "Terms from the app".

*   **Model call**: one request from the Jiuwen agent to its model.
*   **Step**: one tool call that the model chooses, such as one `computer_use` call. The step check in
    `authorizer.py` runs before it and waits at `Arbiter.admit`.
*   **Input call**: a step that sends input to the desktop. **Input event**: one click, key or scroll that an
    input call sends. **Driver**: the component that sends input events (`driver.py`). When a pause cancels an
    input call, `code_loop.py` resets the driver so that no half-sent input stays queued.
*   **Ears**: a local speech detector that reads 20 ms microphone frames and reports speech start and speech
    end. It uses no model call.
*   **Speech model**: the cloud model behind PR 171's `LiveBackend` interface (`gemini-4-live` by default). It
    receives audio and returns a transcript, reply audio and zero or more intents. PR 171 accepts intents only
    in the reply that follows speech end.
*   **Intent**: one of the speech model's tool calls. PR 171 defines `stop`, `pause`, `resume`, `steer` and
    `start_task`. This design adds `not_yet` (early start) and `read_result` (read a conclusion aloud).
*   **Speech start, speech end**: Ears' reports. Ears reports speech end 700 ms after the last voiced frame.
    Times in a clip manifest are named "the manifest's speech start" and "the last voiced frame".
*   **Listen hold**: a new arbiter state, separate from pauses. While it is set, `Arbiter.admit` lets no new
    step start. It cancels nothing, sends no `paused` event, and does not change what other signals do. It
    replaces PR 171's `voice_soft_hold`. In code, `_hold` and `held()` refer to pauses and stops, not to the
    listen hold.
*   **Voice pause**: a pause from a stop word or a spoken `pause`. **Hand pause**: a pause from the Pause
    button, the pause key or `hands_off.py`. Only a voice pause can be resumed by voice.
*   **Correction**: a mid-task instruction, spoken or typed. It reaches the agent as one `steer` call.
*   **Listening language**: the language of the on-device recogniser and of the stop-word list (G12).
*   **Stop words**: English "stop", "pause", "wait", "hold on"; Mandarin 停 ("stop"), 暂停 ("pause"), 等一下 ("wait
    a moment"), 别动 ("don't move"). A Mandarin entry matches as the same run of characters. A stop word counts
    only when it begins within the first two words of an Ears utterance, counted from Ears' speech start, or
    within the first three Han characters in Mandarin. "OK, stop" and 你停一下 ("stop a moment", CUJ 1) match;
    我们不要停在这里 ("let's not stop here") does not. A false match, for example an utterance that begins with 停车
    ("parking"), pauses the task and costs one resume (G3). A stop word pauses the task; only the `stop`
    intent and Esc Esc end it.
*   **Stop-word matcher**: the Rust component that compares the opening words of each recognition result with
    the stop words. A **stop-word match** is one hit.
*   **`VoiceHands`**: PR 171's set of callbacks that `LiveVoice` uses to act on a task. It does not choose
    steps; only the Jiuwen agent does.

### Three paths with separate time budgets

```mermaid
flowchart LR
  mic[Microphone frames<br/>frames.rs, 16 kHz, 20 ms] --> ears[Ears<br/>Rust, local]
  mic --> rec[On-device recogniser<br/>macos.rs]
  ears -- speech start / end --> bridge[Bridge: LiveVoice]
  ears -- audio while speech --> bridge
  ears -- speech start --> spk[Speaker: cut playback]
  rec -- partial text --> stopw[Stop-word match<br/>Rust]
  stopw -- voice_stop_word --> bridge
  bridge -- pause --> arb[Arbiter]
  bridge -- listen hold --> arb
  rec -- partial text, early start --> bridge
  bridge -- audio, checkpoints, task events --> live[Speech model<br/>LiveBackend]
  live -- intents, reply audio --> bridge
  bridge -- steer / start --> hands[Jiuwen agent]
  arb -- admit --> hands
  hands -- every step --> gate[gate.py]
  bridge -- reply audio, read-aloud text --> spk
```

The diagram has three paths, listed below. Two features reuse these arrows. Early start (G11) adds the
recogniser's partial text to the bridge and checkpoints to the speech model. Read aloud (G6) is the speech
model's `read_result`, the bridge's `voice_read_aloud` and the Mac's own voice on the speaker.

1.  **Reflex path, local, target 150 ms.**
    1.  With Cloud voice on, Ears reports speech start, the bridge sets the listen hold, and the Rust side
        stops reply playback.
    2.  In parallel the on-device recogniser produces partial text in the listening language, and the Rust
        side matches it against that language's stop words (Terms of this design). A match sends
        `voice_stop_word` to the bridge, which sends `voice_pause` to the arbiter. The pause takes effect at
        once, because the listen hold is not a pause. The match runs in Rust so that it does not wait for the
        web view.
    3.  A stop word fires at most once per Ears utterance: after a match the stop-word matcher ignores the
        rest of that utterance. The stop-word matcher is off for an utterance that Ears starts at its 30 s
        split, because that utterance continues a sentence. The recogniser can rewrite earlier words in a
        partial result; the stop-word matcher reads only the opening words, and a rewrite after a match is
        ignored.
    4.  In `task` mode Ears runs locally with or without Cloud voice. This design turns off, in `task` mode,
        the recogniser's own restart on a final result (`src-tauri/src/voice/macos.rs:379`) and its 1.5 s
        quiet close (`QUIET`, `voice/mod.rs:102`); the recogniser starts a new recognition result only at each
        Ears speech end. The opening words of a recognition result are therefore the opening words of an Ears
        utterance, and a "go on" after a pause is not re-paused by the earlier stop word.
    5.  The stop-word match works with Cloud voice off and in Private mode; the listen hold and the playback
        cut need Cloud voice.
2.  **Conversation path, cloud, 0.5 to 1.2 s to the intent (PR 171's replay run, Background).** Ears sends
    audio to the bridge only between speech start and speech end. `LiveVoice` forwards it to the speech model.
    The model replies with reply audio and zero or more intents. `LiveVoice` answers each tool call as it
    arrives, as PR 171 does. "Turn handling" says when each intent applies, when steers are delivered and when
    the listen hold clears. Clearing the hold never resumes a pause.
3.  **Agent path, the Jiuwen agent and the step check.** A `steer` cancels the model call in flight and
    re-invokes with the instruction. A step that was chosen before the steer and is waiting at `admit` is not
    run: `run_plan` returns `HELD` and the agent gets `STEERED_NOTE` (`jiuwen_agent.py:293-320`). `LiveVoice`
    delivers a chain's steers once ("Turn handling").

### Who may act by voice in each phase

1.  Voice `resume` resumes only a voice pause.
    1.  PR 171 gives voice pauses and resumes `BUTTON_PRIORITY` (40). This design gives them `VOICE_PRIORITY`
        (35), below the Pause button (40) and `user_input` (50). The arbiter already clears a pause only with
        a resume at least as strong (`arbiter.py:38`, `:136`). A voice resume therefore cannot end a hand
        pause. `LiveVoice` answers the refused tool call "not done: paused by the person".
    2.  A pause stronger than the pause in force replaces it; a hand pause during a voice pause is the case
        that matters (from `hands_off.py`, or a `pause` command from a client other than the overlay, which
        shows only Resume in `paused`). Today the arbiter refuses a second pause (`arbiter.py:121`). On
        replacement `signal()` returns `True` so that its callers (`session.py:221`, `:260`,
        `authorizer.py:485` and `:681`) act as on an accepted pause, `paused` is sent again with the new
        reason and `voice: false`, and `epoch` and `plan_epoch` do not move. Through `session.py:221`, a
        `pause` command during a voice pause also calls `give_back()`, as an accepted `pause` command does
        today.
    3.  Today `session._watch` signals `user_input` only while the arbiter is free (`session.py:258`). This
        design makes it also signal while a voice pause is in force. In `act` mode with no confirmation open,
        any mouse or keyboard input during a voice pause therefore makes it a hand pause, including the
        person's own use of the bar (the shortcut, typing a follow-up). The owner chose this rule: the
        person's hand wins over a later spoken "go on". `hands_off.py` is unchanged.
    4.  The rule is scoped to `act` mode with no confirmation open and "pause on input" on. With that switch
        off the bridge builds no `HandsOff` (`__main__.py:80`), `_watch` does not run, and input leaves a
        voice pause as it is. `_watch` runs only in `act` mode (`session.py:327`) and skips while a
        confirmation is open (`session.py:258`), and the arbiter refuses `user_input` while confirming
        (`arbiter.py:123`). Input within `hands_off.py`'s grace after a start, resume or answer is ignored
        (`hands_off.py:60`, `:88`). In Dry run, in guide mode and in `confirm`, mouse and keyboard input leave
        a voice pause as it is, and a spoken "go on" can resume it. In `paused` the pause key and the bar's
        Resume button send `resume` (`src/core/shortcutRouter.ts:19`, `src/ui/view.ts:501`), which is a hand
        resume and ends a voice pause as well.
    5.  Driver input that lands more than 0.5 s (`OWN_SLACK`) after a cancelled input call counts as the
        person's input and makes the pause a hand pause. The rule treats uncertain input as the person's; the
        G9 test includes a cancelled call.
    6.  For 2 s after a voice pause starts, the pause key does nothing. A person who says "stop" and presses
        the pause key at the same moment would otherwise pause by voice and then resume with the key, because
        the stop word arrives first. The `paused` event gains a `voice` field. The overlay state gains
        `voicePausedAt`, set by a `paused` event with `voice: true` and cleared by one with `voice: false`;
        `routeShortcut` gains a `now` argument. A hand pause leaves the key responsive.
2.  Voice `start_task` is accepted only in `prompt`, which the person reaches by opening the bar. The bridge
    knows the phase from a new command, `voice_phase` (`phase`), that the overlay sends on each phase change
    and once when Cloud voice turns on. Until the first one the bridge treats the phase as not `prompt`. In
    any other phase the bridge answers "not done: open the bar first" and sends no `voice_request`. The
    overlay also ignores a `voice_request` outside `prompt`. `read_result` is accepted in `done`.
3.  A spoken `pause`, and a spoken `stop` that ends the task, are accepted in every running phase: `thinking`,
    `working`, `guiding`, `paused`, `confirm` and `undone` (`RUNNING`, `overlayState.ts:189`).

### The bridge's command loop

`server.serve` reads one stdin line and awaits `session.handle` before it reads the next
(`bridge/openskydive_bridge/server.py:39`). The pause button and the Esc Esc stop arrive on the same stdin. A
voice handler that waits on the network would therefore delay a stop by as long as the network waits: PR 171's
`GeminiLive.open` can wait 15 s to connect and 15 s more for setup. Rule: no voice handler awaits network I/O.

1.  `LiveVoice` runs its connection, its audio sends and its reply reading in one background task. The turn
    state and its timers are not on that task ("Turn handling").
2.  The `voice_speech`, `voice_audio`, `voice_stop_word` and `set_live_voice` handlers only set or clear the
    listen hold, send `voice_pause`, or put an item on that task's queue, and return. `LiveVoice.turn_off`,
    which closes the socket, runs on the background task.
3.  The queue holds at most 30 s of audio (1,500 frames, about 1.4 MB), one full utterance, so that an
    utterance spoken while the connection is opening is sent whole once it opens. The first utterance after a
    quiet minute starts cold, because PR 171 closes the connection after 60 s without speech. When the queue
    is full, new frames are dropped and the count is logged at the end of the utterance. A speech start or end
    is never dropped.
4.  The `voice_speech` handler runs the "Turn handling" row for its event synchronously: it sets the listen
    hold and starts or cancels timers before it queues the activity start or end for the background task. The
    150 ms target therefore does not wait for the background task.
5.  Test: with a backend whose `open()` never returns, a `stop` and a `pause` sent after a `voice_speech`
    `start` and 50 `voice_audio` lines, and after a `set_live_voice` off, each take effect within the time the
    existing arbiter tests allow.

### The listen hold (G2, G9)

PR 171 makes the hold while the person speaks an arbiter pause. A pause cancels the input call under way,
refuses every other pause while it lasts, and is undone with a resume at the end of the utterance (Problem 7).
The listen hold replaces it:

1.  The hold's arbiter parts:
    1.  `Arbiter` gets its own `asyncio.Event`, `_not_listening`, set when no hold is in force, and two
        methods, `listen()` and `unlisten()`. `admit` waits until both `_free` and `_not_listening` are set. A
        resume during a hold does not end it, because the hold never touches `_free`; `free` and `paused`
        ignore `_not_listening`. `listen(running)` does nothing unless the session says a run is going, as
        `signal()` is told today.
    2.  A new method `admit_free()` waits on `_free` only, and `Authorizer.admitted()` (`authorizer.py:496`)
        uses it, so that `reset_when_held` still sees a second pause made during a hold.
    3.  The arbiter gets a second counter, `plan_epoch`, raised with `epoch` by every pause and stop, and also
        by `unlisten()` when the hold delayed a step that was waiting at `admit`. The plan's freshness checks
        read `plan_epoch` in every place they read holds today (S2 item 11b gives the wiring; `plan_runner.py`
        does not change). A `run_plan` step that waited out a hold therefore returns `HELD`, and the plan
        reads the tree again before the step runs.
    4.  Repeated-click agreements (`authorizer.py:395`, `:421` and `:460`) read `epoch`, which a hold leaves
        unchanged, and do not end because of a hold. A `watch_and_click` click that waited out a hold still
        ends its loop as `stale` or `too_slow`, because the picture is older than `MAX_AGE`
        (`watch_click.py:661`, `watch_area.py:851`, `:892`). The click is then not sent; the cost is that room
        talk can end such a loop.
    5.  A step that passed `admit` before speech start and still waits in `_in_front` or `keys.hold()` sends
        its input. G2's "an input call already under way finishes" includes it.
    6.  `begin()` sets `_not_listening`. `LiveVoice` reads whether the hold is set from the arbiter
        (`Arbiter.listening`) and keeps no copy that `begin()` could make stale. A task that starts during an
        utterance (G11, or a typed task) is therefore not held by it.
2.  `listen()` does not set `_hold` (the pause or stop in force) or `_held` (the event that `held()` waits on;
    when it fires, the input call in flight is cancelled), and sends no `paused` event. Pauses and stops
    behave during it as they do today.
3.  `unlisten()` only sets `_not_listening`. A pause that came during the utterance stays.
4.  Only `LiveVoice` calls `listen()` and `unlisten()`, at the points the table in "Turn handling" gives. The
    hold exists only with Cloud voice on, where the speech model resolves each utterance.
5.  Back-to-back utterances, the 60 s cap per hold window and the 5 s timer follow the table in "Turn
    handling". Where PR 171 replaces `_turn` at each `speech_start`, `LiveVoice` instead makes the current
    reply a cut reply.
6.  PR 171's `voice_soft_hold`, `VOICE_SOFT`, `release_soft_hold` and the `kept` case in `VoiceHands.pause`
    are removed. `VoiceHands.pause` becomes a plain `voice_pause`.

Every producer of a pause (the Pause button, `hands_off.py`, a stop word, a spoken pause, a stop) reaches the
arbiter through `Arbiter.signal`. None of them is refused because of listening, since the listen hold is
outside `_hold`.

### Turn handling (G2, G4, G9)

This section gives the rules for when an intent applies, when steers reach the agent and when the listen hold
clears. Items 4 and 5 of "Intents" below narrow which intents are accepted. `LiveVoice` keeps one chain state,
a list of open replies and one steer batch. The state, the batch and the timers change only in synchronous
functions on the bridge's event loop, which the command handlers and the backend reader call without awaiting.
An intent's effect that must wait, such as `stop` cancelling the worker, is scheduled as a task. Only network
I/O (open, sends, close) waits on the background task. A connection that is still opening therefore delays no
state change and no timer.

#### States and terms

States: Quiet (no chain); Speaking (an utterance in progress); Waiting (the utterance ended and the 5 s timer
runs); Released (the hold is clear, the chain has not resolved, and the batch still collects).

*   **Chain**: the utterances from a speech start in Quiet until the state returns to Quiet.
*   **Hold window**: the time from any speech start that sets the hold while it is clear, in any state, until
    the hold next clears. The 60 s cap timer starts with the window and is cancelled when the hold clears,
    including by `begin()`, which `LiveVoice` sees as `Arbiter.listening` turning false.
*   **Quiet guard**: after the 60 s cap or the 5 s timer clears the hold, no hold is set until Ears has heard
    2 s of silence counted from that release. An utterance that starts within those 2 s is not held; stop
    words still pause it.
*   **Connection generation**: a number that `LiveVoice` raises each time it opens or closes a connection. The
    background task tags every backend event with the generation of the connection it was read from, captured
    when that connection opened, and the table ignores events of an older generation. A close that `LiveVoice`
    starts itself (`reply_timeout`, turn off, the idle close, which `LiveVoice` runs after 60 s in Quiet)
    therefore never reaches the "any" row.
*   **Current reply**: the speech model's reply to the latest utterance that has ended.
*   **Cut reply**: a reply that was still open when a new utterance started. It stays open until its end
    marker arrives.
*   **Checkpoint reply**: the reply to an early start checkpoint (Early start). It is added after the open
    replies when the checkpoint is sent.
*   **End marker**: `turn_done`, or `interrupted` for a reply that the model stopped. PR 171's `events_of`
    parses only `turnComplete`; S2 item 12 adds `interrupted` as a `LiveEvent` kind.
*   **Steer batch**: the `steer` texts collected since the last delivery, with the run they were spoken for. A
    delivery joins them into one instruction and calls that run's `steer` once, which costs one preemption
    (R2). An empty batch delivers nothing. When the run ends or another run begins before delivery, the batch
    is dropped and the count is logged. A `steer` that arrives when no task is running is answered "no task is
    running: say it as a new task", as in PR 171.
*   **Chain resolved**: no utterance is in progress, the current reply has its end marker, and no cut reply is
    open.
*   **`reply_timeout`**: a 30 s timer, started on the chain's first entry to Released and not restarted or
    cancelled by a speech start. It ends when the chain resolves or on the "any" row.
*   **Activity start and end**: the backend's explicit turn markers (manual activity detection, PR 171).
*   **Set the hold**: `LiveVoice` calls `listen(running)`, unless the quiet guard is running or the utterance
    started a task under early start (G11). `listen(running)` does nothing when no run is going.

#### Attribution

Backend events carry no turn id, and they arrive in order on one socket. Each reply event belongs to the
oldest open reply until that reply's end marker, then to the next. Input transcriptions (`heard`) belong to
the utterance whose audio is being sent, not to a reply. S0 spike 5 checks that Gemini sends exactly one end
marker for each cut reply, before any event of the next reply, and that the input transcription of an
utterance arrives before the next utterance's audio starts (Open Question 7).

If spike 5 fails, S2c does not start: "Turn handling" is redesigned from the spike's results and reviewed
again.

#### Intents

1.  `stop` and `pause` apply at once, from any reply except a checkpoint reply. A late `pause` can pause the
    task again after the person resumed it; the design prefers a late pause to a missed one.
2.  A `steer` from the current reply or a cut reply goes into the batch and is answered "queued".
3.  `resume`, `start_task` and `read_result` from the current reply apply at once, under the rules of "Who may
    act by voice in each phase". From a cut reply they are answered "not done: the person spoke again".
4.  A checkpoint reply accepts only `start_task` and `not_yet` (Early start, first list, item 3).
5.  A reply to an utterance that started during read-aloud playback, or within 1 s after it, gives only `stop`
    and `pause` ("Spoken replies and barge-in", item 7). Under the echo fallback, a reply to an utterance that
    overlapped playback gives no intent ("Spoken replies and barge-in", item 8). Rust marks each speech start
    with `over_playback` (New protocol lines): `read_aloud` also covers the 1 s after a read-aloud ends.

#### Table

S2 item 13 has one pytest for each row, driven by a fake backend that emits scripted events.

| State | Event | Action | Next state |
| --- | --- | --- | --- |
| Quiet | speech start | set the hold; send activity start | Speaking |
| Speaking | speech end | send activity end; start the 5 s timer | Waiting |
| Speaking or Waiting | 60 s since the hold window began | clear the hold; cancel the 5 s timer; in Speaking also send activity end, drop audio up to Ears' speech end and ignore that speech end; start the quiet guard; start `reply_timeout` unless it is running | Released |
| Waiting | speech start | cancel the 5 s timer; the current reply, if still open, becomes a cut reply; set the hold; send activity start | Speaking |
| Waiting | the chain resolves | cancel the 5 s timer and `reply_timeout`; deliver the batch; clear the hold | Quiet |
| Waiting | the 5 s timer fires | clear the hold; if the hold was set, log `listen_timeout` and start the quiet guard; start `reply_timeout` unless it is running | Released |
| Released | speech start | the current reply, if still open, becomes a cut reply; set the hold; send activity start | Speaking |
| Released | the chain resolves | cancel `reply_timeout`; deliver the batch | Quiet |
| Speaking, Waiting or Released | `reply_timeout` fires | deliver the batch; close the connection, which drops every open reply; clear the hold; cancel the 5 s timer; in Speaking drop audio up to Ears' speech end and ignore that speech end; log `reply_timeout` | Quiet |
| any | the current connection fails or closes (`closed` or `going_away`), or Cloud voice turns off (switch, Private mode, cost cap) | cancel every timer; clear the hold; drop the batch and every open reply, log the number of dropped steers, and, unless the person turned Cloud voice off, show "Voice lost: say it again" in the bar when a steer was dropped | Quiet |

Pairs not in the table are ignored: a speech end outside Speaking (for example when Cloud voice turns on
mid-utterance, or after the "any" row), and an event of a reply that the table dropped. "The chain resolves"
and the 5 s timer cannot happen in Speaking. The next speech start after a closed connection opens a new one,
cold.

#### Bounds

Only the rows into Speaking set the hold. The activity end sent at the cap ends the utterance for "chain
resolved". Each row that clears the hold also cancels the 60 s cap timer. The hold clears when the chain
resolves, when the 5 s timer fires, at the 60 s cap, at `reply_timeout`, and on the "any" row. One utterance
therefore holds the agent for the utterance (at most 30 s) plus at most 5 s after its speech end, including on
a cold connection. One hold window lasts at most 60 s. After each release by the 5 s timer or the cap, the
agent is free until Ears has heard 2 s of silence. An utterance that starts sooner does not hold it. A steer
is delivered at most 30 s after the chain first entered Released: when the chain resolves or at
`reply_timeout`. An utterance in progress when `reply_timeout` fires is dropped, and the person repeats it. A
step chosen under the old instruction may run before that, and the late steer then preempts. A model that
passes M1b (p95 at most 3 s, below the 5 s timer) answers after the timer for at most 5% of first utterances
after an idle close.

### Microphone and speaker lifetimes (G1, G6)

1.  With "Listen during tasks" on, the audio engine opens when the mic switch is on and the bar leaves `idle`,
    and closes when the bar returns to `idle` or the mic switch is turned off. A phase change does not close
    it. Closing it stops any reply that is playing. With "Listen during tasks" off, the engine runs only in
    `prompt`, as today.
2.  `VoiceLink.update` (`src/ui/voice.ts:80`) only switches the recogniser's mode on a phase change. In
    `prompt`, `done` and `failed` the mode is `entry`: the text fills the entry. Today `reduceHeard`
    (`overlayState.ts:378`) fills it only in `prompt`; S2 item 10a makes it fill in all three. In `thinking`,
    `working`, `guiding`, `paused`, `confirm` and `undone` the mode is `task`: the text goes only to the
    stop-word matcher.
3.  The speaker plays through the same engine. Voice processing on that engine's input node needs the output
    on the same engine to remove the app's own speech from the microphone frames. Voice processing is on for
    as long as "Speak replies" is on and the engine is open, and is not switched per reply: switching it
    reconfigures the engine and would leave a gap in the microphone frames at the start of a barge-in (not
    verified). On macOS it lowers other apps' audio while it is on (not measured; S0 spike 4 measures it).
    That is an accepted cost of "Speak replies".

### Who starts a task from speech (G13)

1.  Cloud voice off: in `prompt` the recogniser's final text submits, as today. In `done` and `failed` it
    fills the entry and never submits; the person presses Run.
2.  Cloud voice on: in every `entry` phase the recogniser's text only fills the entry. The speech model's
    `start_task` is the only voice path that starts a task, through PR 171's `voice_request`. The person can
    still press Run on the entry text.
3.  In `task` mode the recogniser never submits, with Cloud voice on or off.

### Ears

Ears runs in the Rust process and, only with Cloud voice on and outside Private mode, writes `voice_speech`
and `voice_audio` lines straight to the bridge's stdin through the shell's command sender (`core.commands` in
`src-tauri/src/app.rs:203`). Audio does not pass through the web view. Ears subscribes to the same frame
source as the recogniser. Today `macos.rs` builds one `FrameSink` that feeds the recogniser. S2 item 8 makes
it pass each frame to both the recogniser and Ears. The microphone is still opened once.

When its frame source stops in the middle of an utterance (the mic switch off, "Listen during tasks" off, the
bar to `idle`), Ears reports speech end at once, and the table runs its Speaking / speech end row.

The first Ears version is an energy detector with a noise floor that adapts over 2 s and a 700 ms hangover
before it reports speech end. `ponytail:` an energy detector reacts to any loud voice in the room. The upgrade
path is a small voice-activity model in the same Rust module, built if CUJ 6 shows the agent held for more
than 20% of the passage.

### New protocol lines

Each line goes into `protocol/fixtures.jsonl` before the code that uses it.

| Direction | Type | Fields | Sent when |
| --- | --- | --- | --- |
| command | `voice_speech` | `state` (`start`, `end` or `partial`), `t_ms`, `text` for `partial`, and `over_playback` (`none`, `reply` or `read_aloud`) for `start` | Ears changes state (`start`, `end`), or, with early start on, the partial text grew by three words or four Han characters in Mandarin (`partial`) |
| command | `voice_phase` | `phase` | the overlay's phase changes while Cloud voice is on, and once when Cloud voice turns on |
| command | `voice_audio` | `pcm` (base64, 16-bit, 16 kHz, 20 ms) | each frame between start and end |
| command | `voice_stop_word` | `word` | the stop-word match finds a word |
| command | `set_live_voice` | `on` (required, as in PR 171); new optional `early_start`, `speak_replies` (booleans) | the person changes Cloud voice or either new switch; resending `on: true` keeps an open connection |
| event | `follow_up_refused` | `reason` | a follow-up during a run whose steer the arbiter refused |
| event | `paused` (existing) | new optional `voice` (boolean) | the arbiter pauses or replaces a pause; `true` for a voice pause |
| event | `voice_reply_audio` | `pcm` (base64, 16-bit, 24 kHz) | the speech model speaks |
| event | `voice_read_aloud` | `text` | the speech model calls `read_result` |

`voice_audio` is 50 lines per second of about 900 bytes each while the person speaks. Ears ends an utterance
after 30 s and starts a new one; the bridge streams and keeps no audio.

The shell refuses `voice_speech`, `voice_audio` and `voice_stop_word` when they come from the web view, in
`hands::from_webview` (`src-tauri/src/hands.rs`), as it refuses `hands_ready` today. Only the Rust voice
module writes them.

### Preemption (G4)

Today `Steering.push` puts the instruction on a queue that openJiuwen reads at the top of its next loop
iteration (`bridge/openskydive_bridge/steering.py:49`). The change:

1.  The Jiuwen agent's `steer` cancels the model call in flight, appends the instruction to the conversation,
    and invokes again. The history up to the cancelled call is kept. A tool call that already started runs to
    its end, because an input event half sent cannot be undone.
2.  `LiveVoice` collects the `steer` intents of a chain and passes one joined instruction to the agent when
    the chain resolves ("Turn handling"). PR 171 measured 0.5 to 1.2 s from speech end to the tool call; the
    time to `turn_done` is not measured, and with audio replies it includes generating the spoken reply. M1
    bounds it. Three corrections in one utterance are one reply with up to three `steer` calls, and they cost
    one preemption (R2). A late reply follows "Turn handling", Bounds. During the utterance the listen hold
    already stops new steps, and the agent starts no model call while it waits at `admit`.
3.  A typed follow-up uses the same `steer` path through `new_instruction` in `session.py:173`. Every steer
    that reaches the agent preempts. The change sits in the Jiuwen agent's `steer` and nowhere else.

Step 1 depends on Open Question 1. If openJiuwen cannot cancel and keep the history, the fallback is to let
the call end and discard its result before the tool runs. That meets R1 in part. The wrong action does not
land, and the wait for the model call remains.

### Early start (G11)

PR 171 accepts a tool call only in the model's reply to a finished spoken turn. Early start needs a reply
before the turn ends. The design adds a checkpoint:

1.  While the person speaks in `prompt` and no task is running, the bridge asks the speech model for a
    decision each time the on-device recogniser's partial text has grown by three words since the last
    checkpoint. In Mandarin, which has no spaces, four Han characters count as three words.
2.  The model answers with `start_task(text)` when the words so far name something it can act on alone. It
    answers with the new intent `not_yet` when they do not. The model's instructions list the cases for
    `not_yet`: a reference that later words will complete ("the file that..."), a sentence that so far names
    only an object and no operation, and any request to delete, send, pay or allow.
3.  `LiveBackend` gets one new method, `checkpoint()`. Each backend implements it in the way its API permits.
    `LiveVoice` accepts a `start_task` or `not_yet` call in the reply to a checkpoint. Every other intent in a
    checkpoint reply is dropped and logged, as PR 171 does for replies to frames.
4.  After an early `start_task`, the rest of the same utterance does not set the listen hold. At speech end
    the model receives the whole utterance and answers with `steer(text)` for the part the task does not have
    yet, or with no intent. If the run finishes while that utterance is still in progress, the session holds
    back the run's `done` until the utterance's reply has its end marker or its 5 s timer fires. A `steer` in
    that reply then reaches the agent as a follow-up on the same task (`session.py:173`), and no second task
    starts (G13). With no `steer`, `done` is sent then.
5.  If the rest of the utterance changes the first clause ("open Mail, no, open Calendar"), the `steer`
    preempts as in G4. A stop word in the same utterance still pauses at once through the reflex path.
6.  With "Start while I speak" off, the Rust side sends no `partial` line, the bridge sends no checkpoint, and
    the model sees only finished turns.
7.  Early start applies only when Cloud voice is on and no task is running. The partial text comes from the
    on-device recogniser in the listening language.

`gate.py` is unchanged. A step that needs a question is asked on screen in the same way, whether the task
started early or not.

Open Question 4 decides how `checkpoint()` is built for Gemini. If the API gives no reply inside an open audio
turn, the Gemini backend closes the turn at each checkpoint and opens the next one with the following audio.
Under that fallback:

1.  At speech end the model has the whole utterance in its conversation, as several turns. The `steer` for the
    rest of the utterance (Early start, first list, item 4) is the reply to the last turn.
2.  Each checkpoint reply is billed as audio output, because PR 171's backend asks only for audio replies
    (`responseModalities: ["AUDIO"]`). The bridge drops checkpoint reply audio and never plays it.
3.  A ten-word sentence makes three checkpoint replies. S0 spike 2 measures the cost of one. If the cost cap
    is reached, Cloud voice turns off and the running task goes on.

### Spoken replies and barge-in (G6)

1.  PR 171's Gemini backend already emits `audio` events, and nothing plays them. The bridge forwards them as
    `voice_reply_audio` when "Speak replies" is on, and only for a reply that produced an intent or a
    `read_result`. The bridge buffers a reply's audio until its first intent call, then plays it; at a
    `turn_done` with no intent the buffer is dropped. A reply to room talk is therefore not played, and every
    spoken reply starts no earlier than its first tool call.
2.  The Rust side plays them through `AVAudioEngine` with voice processing on the input node (Microphone and
    speaker lifetimes, item 3). Voice processing removes the app's own speech from the microphone frames that
    Ears and the recogniser read.
3.  Ears speech start stops playback in the Rust process and empties the play queue, without a round trip to
    the bridge. The bridge learns of the barge-in from `voice_speech` and stops forwarding the reply.
4.  The play queue holds at most 120 s of audio. When it is full, new audio is dropped and the drop is logged
    with its length.
5.  The bridge tells the speech model only that a task finished, failed or asks a question
    (`LiveBackend.note`), with no text from the task. Screen-derived text therefore never reaches the model
    that issues intents.
6.  Reading a conclusion aloud (CUJ 5): the speech model calls the new intent `read_result`, which has no
    arguments. The bridge sends the latest task's summary text (the text the panel shows) to the Rust side as
    `voice_read_aloud`. Rust speaks it with `AVSpeechSynthesizer` in the listening language and plays the
    samples through the same player node, so that barge-in and echo cancellation apply. The summary text stays
    on the computer.
7.  During read-aloud playback, and for 1 s after it, `LiveVoice` accepts only `stop` and `pause` from a reply
    to an utterance that started in that time. Echo that voice processing misses therefore cannot turn the
    summary text into a `steer` or a task.
8.  Echo fallback, if Open Question 3 finds that voice processing does not remove the app's own speech: while
    playback runs, Ears needs a level 10 dB above its normal threshold to report speech start, and `LiveVoice`
    refuses every intent from a reply to an utterance that overlapped playback. Under the fallback a barge-in
    acts only through local stop words. A CI test plays a reply through a loopback stand-in and checks that it
    leads to no intent.

### Typed follow-up in every running phase (G5)

The bridge accepts an instruction mid-task (`session.py:173`). When the arbiter refuses the steer, because the
agent has no `steer` or the task is driven by another agent over MCP, `_follow_up` today ends the running task
and starts the text as a new one (`session.py:171-181`). This design changes that for a follow-up during a
run: the bridge sends `follow_up_refused`, the bar says "This task can't take instructions", and the task goes
on. The overlay refuses it: `TAKES_REQUEST` is `prompt`, `done` and `failed`, in two copies
(`src/core/overlayState.ts:234` and `src/ui/view.ts:550`). The first commit is a vitest that submits text in
`thinking`, `working` and `paused` and fails today. A new `TAKES_FOLLOW_UP` then lets `submit` accept those
phases, and `Controller` sends the text as the existing `follow_up` command (S1).

### Model selection (Open Question 6)

The speech model is the one component on the conversation path that can be swapped without changing the rest
of this design. Gemini (`gemini-4-live`) is PR 171's backend and the default. It has one recorded run: 0.5 to
1.2 s to the intent (Background), and a missed Mandarin "stop a moment" (Background). Each candidate is one
class behind `LiveBackend`; `LiveVoice` and the rest of this design do not change per model.

Candidates to run, in this order:

1.  `gemini-4-live`, PR 171's backend.
2.  OpenAI GPT-Live-1. OpenAI reports 0.798 s turn-taking latency and a Full Duplex Bench result 30 percentage
    points above GPT-Realtime-2.1 (OpenAI's own evaluation); Agora's independent measurement reports that the
    gain is mainly lower jitter. It costs 0.05 USD per minute of open session, about 3 USD for a session open
    for an hour; M5's basis (one sentence every 30 s) is not yet costed. Agora reported that API access was
    waitlist-only at the time of its post. The 0.798 s includes OpenAI's own end-of-turn detection, which M1
    does not use, and support for manual activity start and end with tool calls is not checked. Sources:
    [OpenAI, "Introducing GPT-Live-1 in the API"](https://openai.com/index/introducing-gpt-live-1-in-the-api/)
    (September 2026); [Agora, "OpenAI didn't publish GPT-Live's latency, so we measured
    it"](https://prod.agora.io/en/blog/openai-didnt-publish-gpt-lives-latency-so-we-measured-it).
3.  Realtime models reachable from mainland China, chosen by the colleague who tests there. This document
    names none, because their current versions and APIs were not checked.

A candidate passes when the replay of the committed clips (S2 item 14) meets every criterion:

| ID | Criterion | Pass |
| --- | --- | --- |
| M1 | Time from Ears' speech end to the reply's `turn_done` (when a steer takes effect), over all clips, with a warm connection | p50 at most 0.8 s, p95 at most 1.5 s |
| M1b | The same for the first utterance after PR 171's 60 s idle close | recorded; p95 at most 3 s |
| M2 | Mandarin and English stop clips, and the CUJ 2 redirect clip | the right intent in at least 19 of 20 replays each |
| M3 | The G7 conversation and the three sentences addressed to nobody | zero intents |
| M4 | A tool call before the turn ends (Open Question 4) | recorded as yes or no; "no" means early start uses the close-and-reopen fallback |
| M5 | Cost per hour at one sentence every 30 s, and reachability | under the cost cap; reachable from the EU and from mainland China, or a named second model for the other region |

The criteria are the owner's targets, set in this design; no model has been measured against them. People
leave about 200 ms between turns in conversation (Stivers et al., PNAS 2009, across ten languages). Neither
measured latency reaches that: PR 171's one Gemini run measured 0.5 to 1.2 s with no recorded start point
(Background), and OpenAI reports 0.798 s for GPT-Live-1; the two are not measured the same way. The listen
hold and stop words are local for this reason. M1 bounds only the conversation path. What the person waits
from the last word is M1 plus Ears' 700 ms. The local paths (G2 at 150 ms, G6 at 200 ms) do not depend on the
model. The replay prints one table row per candidate and criterion. The colleague in China runs the same
command and sends back the table. Which model becomes the default when more than one passes, and how the panel
names it, stays in Open Question 6. If no candidate passes, Gemini ships with "Start while I speak" disabled,
and the failed criteria are listed in `docs/live-voice.md`.

### What leaves the computer

| Item | Destination | When |
| --- | --- | --- |
| Microphone audio, only between speech start and speech end, including other people's voices in the room | the speech model's provider (Google, for `gemini-4-live`) | Cloud voice on, not in Private mode |
| Task events: finished, failed or asks a question, with no task text | the same endpoint | Cloud voice on |
| Partial transcript text at checkpoints | the same endpoint | "Start while I speak" on |

Another backend (Model selection) sends the same items to its own provider, and the README names the provider
of each backend that ships. No screen frames are sent. PR 171 has a `LiveVoice.frame` method, but nothing in
the app calls it, and this design adds no caller. The summary read aloud is spoken on the Mac. Nothing new is
written to disk. The run log records each intent and the length of its text, as PR 171 does.

### Base branch (D1, decided)

The work stacks on PR 171's branch `claude/live-port`. Its author has agreed to rebase it in coordination with
the owner. Each build step is one branch based on the step before it, and the lowest one is based on
`claude/live-port`. When PR 171 merges, the lowest branch is rebased onto `main` and retargeted. Before the
first step, the conflict between `claude/live-port` and `main` is resolved on that branch by its author.

### Test plan (D2, decided)

Automatic tests use synthesized audio. A person tests the live app as QA. Each goal has at least one test of
each kind, except G8, whose test is the set of human cases for the four video rows (H1, H3, H5, H7) together
with their automatic rows (G2, G4, G6, G7). The human case for G1 is H13.

#### Test audio

1.  A script speaks each test sentence with macOS `say` in two voices per language (Mandarin and English), at
    16 kHz, mono, 16-bit. The sentences are the video's four voice rows, the stop words, CUJ 3 and CUJ 4,
    three sentences addressed to nobody, and the G7 conversation: 90 s of two Mandarin voices that use 停, 不停,
    停车 and 等一下 inside sentences, and four sentences that begin with 等一下 ("wait a moment", a stop word, here
    meaning "in a moment") or 不停 ("keeps on", which begins with the stop word 停). They do not address the
    agent, but each starts with a stop word: the manifest marks each `expect: pause`, and each pauses the task
    once.
2.  The same script mixes each sentence over babble made from four other `say` voices at three levels: none,
    10 dB below the speech, and equal to the speech. The mix uses a fixed seed.
3.  The output is committed as WAV files with a manifest that gives each file's text, language, babble level
    and speech start and end in milliseconds. The files are generated once on a Mac, because the CI runners
    have no `say`. About 60 files of 2 to 5 s each and one of 90 s, about 9 MB.
4.  No file contains a real person's voice. The video's audio is not used in tests.

#### Automatic tests

| Goal | Test | Runs in CI |
| --- | --- | --- |
| G1 | vitest: a long final sentence heard in `done` or `failed` fills the entry and gives no `start`, with Cloud voice off and on | yes |
| G1 | vitest: with "Listen during tasks" on, `VoiceLink` keeps the source running across every phase change except to `idle`, with the right mode for each phase; with it off, the source runs only in `prompt` | yes |
| G2 | pytest: a clip starts between two steps with the fake backend; zero input events between speech start and the resolved intent | yes |
| G2 | Rust: stopping Ears' frame source mid-utterance gives one speech end at once | yes |
| G2 | Rust: Ears reports speech start within 100 ms of the manifest's start for every clip, at babble levels up to 10 dB below the speech; at equal level no pass threshold is set, and H7 records the held time | yes |
| G2, G9 | pytest: with a backend whose `open()` never returns, `stop` and `pause` sent after speech start and 50 audio lines take effect in the existing bound | yes |
| G3 | Rust: each stop clip, replayed 20 times through Ears and a scripted recogniser stand-in, gives one `voice_stop_word` (this tests the stop-word matcher, not recognition); a stop word after the opening words gives none; 20 sentences with no stop word give none | yes |
| G3 | vitest: within 2 s after a `paused` event with `voice: true`, the pause key gives no intent; after 2 s, or after a `paused` event with `voice: false`, it gives `resume` | yes |
| G4 | pytest: one utterance with three `steer` intents gives one cancelled call and one new call | yes, after the spike for Open Question 1 |
| G4 | pytest: a step parked at `admit` during a listen hold, then a steer, then `unlisten()`, sends zero input events | yes |
| G4 | pytest: a backend that sends `turn_done` only after every tool response still delivers a queued steer; a second speech start between a reply's `call` and its `turn_done` keeps the call received | yes |
| G5 | vitest: `submit` in `thinking`, `working` and `paused` sends one follow-up each | yes |
| G6 | Rust: playback stops within 200 ms of a speech start that Ears reports | yes |
| G6 | pytest: `read_result` sends `voice_read_aloud` with the summary; the note sent to the backend contains no task text | yes |
| G7 | pytest: the G7 conversation and the three sentences addressed to nobody, through the fake backend and the stop-word matcher, during a task, in `paused` after a Pause button press and in `done`, start no task, send no `steer` and resume nothing; nothing pauses except each of the four `expect: pause` sentences, once; a voice `resume` after a Pause button press and a voice `start_task` in `done` are refused | yes |
| G9 | the existing tests for `gate.py`, `hands_off.py` and `scope.py`, unmodified | yes |
| G9 | pytest: during a listen hold, the Pause button, `user_input`, `voice_pause`, a stop word and `stop` each take effect and stay after `unlisten()`; a listen hold cancels no input call and sends no `paused` event; a resume during a listen hold keeps `admit` waiting | yes |
| G9 | Rust: `hands::from_webview` refuses `voice_speech`, `voice_audio` and `voice_stop_word` | yes |
| G9 | pytest: a `run_plan` step that waited out a listen hold returns `HELD` and the plan looks again, and a repeated-click agreement survives it; `user_input` during a voice pause makes a later voice resume refused | yes |
| G9, G3 | pytest: in `act` mode, a fake `HandsOff` that reports input during a voice pause, including after a cancelled input call, makes a later voice resume refused; in Dry run, with a confirmation open and with "pause on input" off the same input leaves the voice resume accepted | yes |
| G10 | Rust and vitest: a fresh settings file and a v0.2.0 settings file both load with "Listen during tasks" off; the bar starts with Cloud voice, "Speak replies" and "Start while I speak" off | yes |
| G11 | pytest: with "Start while I speak" on, the CUJ 3 clip gives the first input event before its end and the CUJ 4 clip gives none; with the switch off, neither does | yes, after the spike for Open Question 4 |
| G12 | Rust: the recogniser is built with the chosen locale, not `navigator.language`, when the setting is not "follow macOS" | yes |
| G13 | vitest and pytest: one utterance in `prompt` gives one `start`, with Cloud voice on and off | yes |
| G2, G4, G11 times | `qa/replay/live_voice.py` with the real speech model, extended with timing marks | no: it runs only when the person asks, because it sends audio to the cloud and costs about 1.4 USD an hour at one sentence every 30 s (PR 171's measurement) |

R5's evidence is a run outside CI on a Mac (S6 item 1): each stop clip is played 20 times through
`OPENSKYDIVE_VOICE_WAV` into the real recogniser, at each babble level, and the pauses are counted. G3's
on-device recogniser and G6's echo cancellation need the Mac's own audio hardware. CI cannot test them, and
the human cases H1, H1b, H5 and H10 cover them.

#### Human live QA

Every case with a running task starts with "Listen during tasks" on, except where the case says otherwise
(H13). A person runs these cases on a Mac with the build under test, with the built-in microphone and
speakers, in a room with no other speech or music except where a case asks for it (H7). The record names the
Mac model and the speaker volume. The record for each case uses the result template in
`qa/voice-zh/human-script.md` (uncommitted today, on branch `claude/video-analysis-testing-361bc2`; S6 item 2
copies it into this stack), including the time from the last word to the first reaction. A person runs them
before each release that changes voice, and whenever the person asks.

In this table, "you" is the person running the case.

| ID | Covers | Setup and speech | Pass when |
| --- | --- | --- | --- |
| H1 | G2, G3, CUJ 1, video 1:20 | Cloud voice on, listening language Mandarin; during a task say "Stop a moment, look at this" in Mandarin | No new step starts after you start speaking (a click already under way may finish). The bar shows "Paused: heard '停'". Repeat 10 times: 10 of 10 pause. |
| H1b | G3, CUJ 1 | "Listen during tasks" on, Cloud voice off, listening language Mandarin; during a task say the Mandarin for "stop" | The task pauses within 2 s of the word, and the bar says to press Resume. Repeat 10 times: 10 of 10 pause. |
| H2 | G3, CUJ 1 | "Go on" after H1 | The task resumes at the same step. |
| H3 | G4, CUJ 2, video 3:06 | "Use Antigravity for this, not VS Code", in Mandarin, during an edit in VS Code | The agent leaves VS Code without finishing the edit. |
| H4 | G11, CUJ 3 | "Open Mail and archive the newsletters", switch on | Mail opens before you finish the sentence. The newsletters are archived. |
| H5 | G6, CUJ 5, video 2:10 | "Speak replies" on; "Read your conclusion aloud", in Mandarin, after a task, then speak during the reply | The conclusion is spoken in Mandarin. It stops when you speak. The app's own voice starts nothing. |
| H6 | G11, CUJ 4 | "Open the file that I sent Bob", switch on | Nothing is clicked while you speak. |
| H7 | G7, CUJ 6, video 3:45 | Two people talk in Mandarin near the Mac for 90 s during a task, then 30 s after a Pause button press, then 30 s in `done` | No task starts, none is redirected, the hand pause is not resumed, and the app speaks no reply. Nothing pauses except talk that begins with a stop word; record each such pause. Record the held time from the run log. |
| H8 | G5, CUJ 7 | Type an instruction during a task, with the mic switch off | The same task takes the instruction. |
| H9 | G10 | Turn on Private mode, then speak during a task | Cloud voice turns off, and the run log shows no connection to the speech model's host while you speak. |
| H10 | G12, G3, CUJ 1 | Mac in English, Listening language set to Mandarin; during a task, say the Mandarin for "stop" | The task pauses. Repeat 10 times: 10 of 10 pause. |
| H11 | G9, CUJ 1 | During a task, start a long sentence and move the mouse while speaking | The task pauses for the mouse and stays paused after you stop speaking. |
| H12 | G13, CUJ 3 | Cloud voice on, bar open in `prompt`; say "open the calculator" | One task starts. |
| H13 | G1, CUJ 1 | "Listen during tasks" on, Cloud voice off; say "stop" in `thinking` and `working`, then "open the calculator" in `done` | The task pauses in `thinking` and `working`; in `done` the sentence fills the entry and no task starts. With the switch off, nothing happens in `thinking` and `working`. |
| H14 | G3, CUJ 1 | Cloud voice on, `act` mode, "pause on input" on; during a task say "stop", move the mouse, then say "go on"; then press the pause key | "Go on" does not resume, and the bar asks for Resume. The pause key resumes the task. |

The existing 26-case script `qa/voice-zh/human-script.md` covers the video's agent task rows. Its cases I1, I5
and A5 point to H1, H3 and H5.

## Alternatives Considered

Alternatives A to C come from the SGLive v3 evaluation (Background). The owner rejected Alternatives D to F
while this document was drafted.

### Alternative A: The speech model also chooses the clicks

The speech model receives action tools (candidate V-D) or a point tool plus a local click model (candidate
V-E). It hears the person and acts in one stream.

*   **Pros**: No model call per step. A correction is more audio in the same stream, with no steering queue.
*   **Cons**: In the v3 pilot, V-D failed the form task and needed 10 to 15 model replies per run. The
    prototype code is on another machine and in no remote branch. The model would act in replies to screen
    frames, which PR 171's rule forbids because the screen is untrusted.
*   **Reason for Rejection**: No candidate passed the pilot. It is listed as a further speed improvement under
    Non-Goal 1.

### Alternative B: Fully local voice

Ears, the on-device recogniser and keyword rules replace the cloud speech model.

*   **Pros**: No audio leaves the Mac. No cost per hour. It runs in Private mode.
*   **Cons**: No spoken reply. A keyword rule cannot turn "use Antigravity for this, not VS Code" into a
    correction.
*   **Reason for Rejection**: It does not meet CUJ 2 or CUJ 5. Its reflex part is kept as the reflex path, and
    it is the only voice path in Private mode.

### Alternative C: The speech model alone detects "stop"

No local stop-word match. Every pause waits for the speech model's intent.

*   **Pros**: One fewer component. No false local matches.
*   **Cons**: PR 171's run transcribed the Mandarin for "stop a moment" as a different phrase and made no
    pause call. The pause would wait 0.5 to 1.2 s (PR 171's replay run, Background).
*   **Reason for Rejection**: R5 requires "stop" to pause in 20 of 20 replays, and the model alone missed it
    in the only run on record.

### Alternative D: Full streaming without a listen hold

With "Start while I speak" on, speech never holds the agent. Only stop words pause, and every utterance is
appended as an instruction while the agent acts.

*   **Pros**: Closest to candidate V-D, where the agent acts while the person speaks. One rule, with no
    checkpoints.
*   **Cons**: A correction without a stop word waits for the current step, which is Problem 2. "No, the other
    one" lands after the wrong click.
*   **Reason for Rejection**: It makes R1 worse. The owner chose early start within one utterance, with the
    model deciding when to wait (G11).

### Alternative E: Merge PR 171 first, or copy its parts

Two other bases: wait for PR 171 to be reviewed and merged, then build on `main`; or copy `live_port.py`,
`live_voice.py`, `live_gemini.py` and the arbiter signals into a first PR in this stack.

*   **Pros**: A base that no other branch rebases.
*   **Cons**: Merging first waits on review of 1,446 lines and on a maintainer. Copying makes two diverging
    versions of the same files.
*   **Reason for Rejection**: Stacking on `claude/live-port` costs coordinated rebases, which PR 171's author
    has agreed to (D1).

### Alternative F: Test with the video's own audio

Clips cut from the reference video, alone or layered with synthesized clips and human cases.

*   **Pros**: Tests the literal video, with real speakers and crosstalk.
*   **Cons**: G3's 20-of-20 rate cannot be measured with one take per line. A failure does not separate a
    product defect from a defect in the phone recording. The track contains other people's voices, which
    cannot be committed.
*   **Reason for Rejection**: The owner chose synthesized audio for the automatic tests and a person in a live
    room for QA (D2).

## Risks and Mitigations

| Risk | Effect | Mitigation | Where |
| --- | --- | --- | --- |
| A voice handler waits on the network | A stop or pause waits behind it, up to 30 s | No voice handler awaits network I/O; a 30 s audio queue | The bridge's command loop |
| A cold connection | The first utterance after a quiet minute is late; the hold clears before the reply, and the step chosen before the utterance may run | The 30 s queue keeps the whole utterance; the late steer is delivered once and preempts; M1b measures it | Turn handling |
| Bystanders resume or start tasks | Room talk undoes the person's pause or starts a task in `done` | Voice resumes only voice pauses; voice starts tasks only in `prompt` | Who may act by voice in each phase |
| Voice processing lowers other apps' audio | Media in a task plays quieter while "Speak replies" is on | Off unless "Speak replies" is on; S0 spike 4 measures it | Microphone and speaker lifetimes |
| No model meets M1 to M5, or none is reachable from China | Slower or no conversation path in a region | Gemini ships with early start off; a named second model per region | Model selection |
| A wrong early `start_task` | The agent acts on half a sentence | The `not_yet` cases; `gate.py` asks before risky steps; a later `steer` preempts | Early start |
| A stop word in room talk, or a false match | The task pauses, the input call is cancelled, and the person resumes once | Stop words count only at the start of an utterance; the bar says why it paused and how to resume; G7 counts four expected pauses | Terms of this design, G3, G7 |
| Screen text reaches the speech model | A web page with instructions written into it steers or starts a task | Notes contain no task text; conclusions are read on the Mac; during read-aloud only `stop` and `pause` are accepted | Spoken replies and barge-in (G6), items 5 to 7 |
| Echo cancellation fails | The app hears itself, cuts its reply, and its audio is taken as speech | Raised threshold during playback; intents refused in replies to utterances that overlapped playback | Spoken replies and barge-in (G6), item 8 |
| The provider cannot be reached | Every utterance would hold the agent; with Cloud voice on, speech in `prompt` cannot start a task | The hold is released by the 5 s timer, or at once when the connection fails or closes (an `open()` can wait up to 30 s before it fails); the person presses Run on the entry text (G13) | Turn handling |
| A late event from an earlier reply | A correction is credited to the wrong utterance or lost | Events are attributed by order and end markers; S0 spike 5 checks the order; if it fails, S2c waits for a redesign | Turn handling |
| Room talk holds the agent | The task makes no progress while people talk | 60 s cap on each hold window; after a release by the cap or the 5 s timer, no new hold until 2 s of silence; the Ears upgrade at 20% held | Turn handling |
| openJiuwen cannot cancel a call | Corrections still wait for the model call | Discard the result before its tool runs | Preemption |
| Other people's voices go to the speech model's provider (Google for `gemini-4-live`) | Bystanders are recorded by a cloud service | Named in "What leaves the computer" and the README; Cloud voice is off after install | What leaves the computer |
| Cost | Early start or room talk raises the hourly cost | The cost cap turns Cloud voice off; the task goes on | Non-Functional Requirements |
| The mic listens in tasks for users who never chose it | Unexpected pauses and listening | "Listen during tasks" is off after install | Terms from the app, G10 |

## Non-Functional Requirements

*   **Security and privacy**: `gate.py`, `hands_off.py` and `scope.py` get no diff. `arbiter.py` gets the
    three changes listed in G9. None of them makes a pause weaker: a test checks that every pause source takes
    effect during a hold. A stop or a pause is never queued behind voice traffic, because no voice handler
    awaits network I/O. The voice lines that go to the cloud can come only from the Rust voice module
    (`hands::from_webview` refuses them). The speech model keeps PR 171's tool list plus `not_yet` and
    `read_result`, and none of its tools answers a question or allows a step. A tool call is accepted only in
    the reply to a finished utterance or to a checkpoint. The speech model receives no text from a task. Voice
    resumes only a voice pause and starts a task only in `prompt`. No key appears in a log, event or fixture:
    `GEMINI_API_KEY` stays in the request header, as in PR 171, and `redact.py` scrubs it. Private mode turns
    Cloud voice off, and the reflex path is the only voice path left.
*   **Performance**: The time targets are G2 (150 ms), G6 (200 ms) and G4 (at most 3.2 s from the last voiced
    frame); step S6 measures them. One utterance's listen hold lasts for the utterance (at most 30 s) plus at
    most 5 s after its speech end, including on a cold connection, and one hold window at most 60 s. The reply
    play queue holds at most 120 s. `voice_audio` is about 45 KB/s on the bridge's stdin while the person
    speaks, and nothing while they are silent.
*   **Cost**: PR 171 measured about 1.4 USD an hour with one sentence every 30 s. If the API gives no reply
    inside an open audio turn (Open Question 4), early start adds one audio reply per checkpoint, about three
    for a ten-word sentence (Early start). The cost cap applies unchanged.
*   **Rollout and rollback**: "Listen during tasks", Cloud voice, "Start while I speak" and "Speak replies"
    are off after install. With all four off, two things differ from v0.2.0: typed follow-ups mid-task (G5)
    and the listening language setting (G12). Nothing is held and no audio leaves the Mac. S1 to S6 are each
    one PR, except S2, which is three (Verification Plan). Steps are reverted newest first.
*   **Stored settings**: Two new fields in `src-tauri/src/settings.rs`: `listenDuringTasks`, default `false`,
    and `listeningLanguage`, default `"system"`, through the struct's existing `#[serde(default)]`. A settings
    file written by v0.2.0 loads with "Listen during tasks" off and the language following macOS; Cloud voice
    keeps PR 171's default, off. A test loads such a file. "Start while I speak" and "Speak replies" are in
    the panel beside Cloud voice; "Listen during tasks" and the language are in Settings under Voice, because
    they apply with Cloud voice off.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

Each step is one pull request, except S2, which is three (S2a, S2b, S2c; see S2), stacked: S1 is based on
`claude/live-port`, and each later step is based on the one before. S0 runs first and writes no product code.
Every step from S1 to S5 starts with a failing test, listed first in the step. Line numbers refer to `main` at
`bbccf45` unless marked as PR 171's; on `claude/live-port` some move (for example `overlayState.ts:234` is
`:249` there). A real model is called only when the person asks (AGENTS.md), because the call sends audio to
its provider. A new protocol line goes into `protocol/fixtures.jsonl` in the same step, before the code that
uses it.

### S0: Spikes (no PR)

Five measurements in scratch scripts outside the repository. Their results are added to this document's Open
Questions before S1 starts.

1.  Open Question 1: start an openJiuwen 0.1.21 invoke against a stand-in model that answers slowly, cancel it
    mid-call, append a user message and invoke again. Pass: the second invoke's model input contains every
    earlier message and the new one.
2.  Open Question 4: open a `gemini-4-live` session, send 2 s of audio without ending the turn, and request a
    reply. Pass: a tool call arrives before the turn ends. Record its delay and the cost of one checkpoint
    reply.
3.  Open Question 2: make each stop word with macOS `say` in the spike script, play it through
    `OPENSKYDIVE_VOICE_WAV`, and log the time from the clip's first voiced frame to the first partial result
    that contains the word. No pass bar: the times go into R5's evidence and into H1b's 2 s bound.
4.  Open Question 3: play a recorded reply through the built-in speakers on an `AVAudioEngine` with voice
    processing on, and run a stand-in energy detector with Ears' thresholds on the microphone frames. Pass: it
    reports no speech start. If it fails, S5 turns the echo fallback on. The spike also records how far
    another app's audio drops while voice processing is on, and the gap in microphone frames when it is
    switched on and off.
5.  Open Question 7: on a `gemini-4-live` session, 20 times each: (a) start a second utterance while the reply
    to the first is still streaming, with and without a tool call in the first reply; (b) start a second
    utterance after the activity end and before the first reply's first event; (c) let a reply with a tool
    call finish uncut; (d) send a checkpoint and let its reply finish. Pass: in (a) and (b) each cut reply
    ends with exactly one `interrupted` or `turnComplete` and no event of the next reply comes before it; in
    (c) and (d) each reply ends with exactly one `turnComplete`, after the tool response; input transcriptions
    arrive before the next utterance's audio starts. If any case fails, S2c does not start until "Turn
    handling" is redesigned.

If spike 1 fails, S3 uses the fallback in "Preemption (G4)". If spike 2 fails, S4 uses the close-and-reopen
checkpoint and logs its cost per hour. If spike 5 fails, S2c waits for a redesign of "Turn handling".

### S1: Typed follow-up in every running phase (G5)

#### 1. `tests/controller.test.ts`, `tests/overlayState.test.ts`, `bridge/tests/test_session.py` (Modify)

*   **Type / Scope**: vitest and pytest, written first.
*   **Proposed Changes**: `ui/submit` in `thinking`, `working` and `paused` sends one `follow_up` with the
    running task's id and the typed text, keeps the phase and the step list, and empties the draft; in
    `guiding`, `confirm` and `undone` it sends nothing. In the bridge, a `follow_up` during a run whose steer
    the arbiter refuses sends `follow_up_refused` and does not start a task. Each fails before the change.

#### 2. `protocol/fixtures.jsonl`, `bridge/openskydive_bridge/protocol.py`, `src/core/protocol.ts` (Modify)

*   **Type / Scope**: protocol.
*   **Proposed Changes**: the `follow_up_refused` event with `reason`, in `protocol/fixtures.jsonl` first, and
    in `EVENT_FIELDS` in `protocol.ts`.

#### 3. `src/core/overlayState.ts` (Modify)

*   **Type / Scope**: overlay state machine.
*   **Proposed Changes**: a new exported `TAKES_FOLLOW_UP` (`thinking`, `working`, `paused`); `TAKES_REQUEST`
    keeps its meaning (starts a task). In `TAKES_FOLLOW_UP` with a running task, `submit` keeps the phase, the
    steps, `request` and `startedAt`, sets `followUp` to the text and `draft` to the empty string, and does
    not go through `toIdle`. `follow_up_refused` sets the bar's message to "This task can't take
    instructions".

#### 4. `src/ui/controller.ts` (Modify)

*   **Type / Scope**: overlay controller.
*   **Proposed Changes**: in `Controller.submit`, when the phase before is in `TAKES_FOLLOW_UP`, send
    `follow_up` with `task` set to the running task's id, `text` set to `followUp`, `previous_request` set to
    `request` and `previous_summary` set to the latest step summary or the empty string. Other phases keep
    today's path (`controller.ts:108-134`).

#### 5. `src/ui/view.ts` and `tests/view.test.ts` (Modify)

*   **Type / Scope**: bar view.
*   **Proposed Changes**: the second copy of `TAKES_REQUEST` (`view.ts:550`) is removed, and `view.ts` imports
    both constants from `overlayState.ts`. The entry is editable in `TAKES_FOLLOW_UP` (`view.ts:746`), with
    the placeholder "Add to the task". The entry's value is set from `draft` on each render, which clears it
    after a follow-up. Test: the entry is present and enabled in `working`, and empty after a submit.

#### 6. `bridge/openskydive_bridge/session.py` (Modify)

*   **Type / Scope**: bridge.
*   **Proposed Changes**: `_follow_up` during a run whose `Action.STEER` signal the arbiter refuses sends
    `follow_up_refused` with the reason and returns, in place of calling `_begin` (`session.py:171-181`).
    Outside a run it behaves as today.

### S2: Test audio, listen hold, microphone in every phase, Ears, stop words (G1, G2, G3, G7, G9, G12, G13)

S2 ships as three PRs, in this order. S2a: `arbiter.py` and the bridge files that read it (item 11b), so that
the safety change is reviewed on its own. S2b: the reflex path with Cloud voice off (items 1 to 11a and 11c:
test audio, protocol, Ears, stop words, the microphone in every phase, the listening language, and the bridge
handlers for stop words and phases; G1, G3, G12, and G13 with Cloud voice off). S2c: `LiveVoice` turn handling
(items 12 to 14). Items keep their S2 numbers. Estimated changed lines of code (inference, before tests): S2a
about 200, S2b about 450, S2c about 500. S2b and S2c are above CONTRIBUTING.md's 300-line aim; if either
passes 500 it splits again (S2b into clips, Ears and stop words, then the microphone lifecycle and settings;
S2c into the background task, queue and handlers, then the turn table, attribution and steer batch), each part
with its own tests.

#### 1. `qa/voice-clips/make_clips.py` (Create)

*   **Type / Scope**: script, run by hand on a Mac.
*   **Proposed Changes**: reads `qa/voice-clips/sentences.json`, runs `say` with two voices per language,
    resamples to 16 kHz mono 16-bit, mixes babble at three levels with a fixed seed, and writes WAV files and
    `manifest.json`, copying each sentence's `expect` into the manifest. It finds the manifest's speech start
    and the last voiced frame from the clean clip's sample levels.

#### 2. `qa/voice-clips/sentences.json` (Create)

*   **Type / Scope**: test data.
*   **Proposed Changes**: each sentence with its id, language, use and optional `expect` (`pause` for an
    expected false match): the four video voice rows, the stop words, CUJ 3, CUJ 4, three sentences addressed
    to nobody, the 90 s G7 conversation and its four `expect: pause` sentences.

#### 3. `qa/voice-clips/*.wav` and `qa/voice-clips/manifest.json` (Create)

*   **Type / Scope**: generated fixtures, about 9 MB.
*   **Proposed Changes**: the output of `make_clips.py`, committed so that Linux CI can use them.

#### 4. `protocol/fixtures.jsonl` (Modify)

*   **Type / Scope**: protocol contract.
*   **Proposed Changes**: one line each for `voice_speech` (`start`, `end`), `voice_audio`, `voice_stop_word`,
    `voice_phase`, and `paused` with `voice`.

#### 5. `bridge/openskydive_bridge/protocol.py` and `src/core/protocol.ts` (Modify)

*   **Type / Scope**: protocol shapes.
*   **Proposed Changes**: the shapes of the four commands and the `paused` field in item 4, from the table in
    "New protocol lines". `protocol.py` gains a number type for `t_ms` that refuses booleans. `parseEvent` in
    `protocol.ts` copies `voice` on `paused`, as it copies `until_ms` on `hands`. `t_ms` is milliseconds on
    Ears' frame clock (`Frame.t_ns` divided by 1,000,000).

#### 5a. `src-tauri/src/hands.rs` (Modify)

*   **Type / Scope**: Tauri shell, web-view command filter.
*   **Proposed Changes**: `webview_may_send` (`hands.rs:50-53`) refuses `voice_speech`, `voice_audio` and
    `voice_stop_word`, as it refuses `hands_ready`, and the drop message at `app.rs:211` names the line it
    dropped. The existing test at `hands.rs:761-767` is extended with each line.

#### 6. `src-tauri/src/voice/ears.rs` (Create)

*   **Type / Scope**: Rust module.
*   **Proposed Changes**: `Ears::push(&Frame) -> Option<SpeechEdge>`, where `SpeechEdge` is `Start { t_ns,
    split }` or `End { t_ns }`, and `split` is true for a start at the 30 s split. Energy threshold 12 dB
    above a noise floor that adapts over 2 s (a starting value, tuned on the clips), a start after 60 ms above
    the threshold, an end after 700 ms below it, and at most 30 s per utterance. Has the `ponytail:` comment
    from the Technical Plan. Unit tests load each manifest clip with `frames::read_wav` and `Framer`
    (`frames.rs:107`, `:32`) and assert that Ears reports `Start` within 100 ms of the manifest's speech
    start. `ears.rs` builds on every target, so that Linux CI runs it.

#### 7. `src-tauri/src/voice/stop_words.rs` (Create)

*   **Type / Scope**: Rust module.
*   **Proposed Changes**:
    *   `Language` is `English` or `Mandarin`. The locale maps to a language: `en-*` to English; `zh-CN`,
        `zh-SG` and `zh-Hans-*` to Mandarin; anything else, including `zh-TW`, to no list.
    *   `StopWords::new(language)` and `StopWords::feed(partial: &str) -> Option<&'static str>`. Matching
        ignores case and strips punctuation, because the recogniser adds it ("OK, stop"). English entries
        match as whole words; a Mandarin entry matches as the same run of consecutive characters (等一下 needs
        all three). An entry must begin within the first two words, or within the first three Han characters
        in Mandarin.
    *   After one match it returns nothing until `reset()`, which runs when a new recognition result starts.
        `off_until_reset()` turns matching off for an utterance that starts at the 30 s split. On a `Start`
        with `split`, `mod.rs` runs, in order: the new recognition result, `reset()`, then
        `off_until_reset()`.
    *   Unit tests: each list; 20 sentences with none; the G7 conversation sentences; a stop word after the
        opening words (no match); a growing partial that contains one stop word (one match); a rewritten
        partial after a match (no second match); a reset; a split start (no match).

#### 8. `src-tauri/src/voice/mod.rs` and `src-tauri/src/voice/macos.rs` (Modify)

*   **Type / Scope**: Rust voice module.
*   **Proposed Changes**: the microphone tap passes each frame to the recogniser and to Ears. The engine opens
    on `voice_start` and closes on `voice_stop`, as today. A new `voice_mode(mode, phase)` command switches
    between `entry` (text fills the entry) and `task` (text goes only to the stop-word matcher) without
    closing the engine; `phase` tells Rust whether it is `prompt` (S4 item 5). `voice_start` reads the
    listening language from settings itself and uses the macOS language when it is `system`; it no longer
    takes a locale argument. Ears runs in both modes, with or without Cloud voice; the stop-word matcher runs
    only in `task` mode. In `entry` mode the recogniser keeps today's restart and `QUIET` close. In `task`
    mode its own restart on a final result (`macos.rs:379`) and its `QUIET` close (`Session::watch_quiet`,
    `macos.rs:425`) are off, and it starts a new recognition result only at each Ears speech end. Ears edges
    (`voice_speech`) and audio frames (`voice_audio`) are written to the bridge, in both modes, only while
    Cloud voice is on. When the listening language changes, the engine is closed and opened again.
    `voice_stop_word` is written whenever the matcher finds a word in `task` mode.

#### 9. `src-tauri/src/app.rs` (Modify)

*   **Type / Scope**: Tauri shell.
*   **Proposed Changes**: `app.rs` registers `voice_mode` with the other commands (`app.rs:1529-1571`) and
    gives the voice module a clone of the bridge command sender. The bridge-output sink (`app.rs:1440`) reads
    each `live_voice` event into a shared Cloud voice flag, cleared when the bridge exits; the voice module
    reads that flag. A Rust test feeds `live_voice` lines and checks the flag.

#### 10. `src/ui/voice.ts`, `src/ui/controller.ts`, `src/main.ts`, `src/settings/api.ts` (Modify)

*   **Type / Scope**: overlay voice link.
*   **Proposed Changes**: with "Listen during tasks" on, `VoiceLink.update` starts the source when the mic
    switch is on and the phase leaves `idle`, stops it on `idle` or mic switch off, and otherwise only calls
    the source's new `mode(mode, phase)`: `entry` in `prompt`, `done` and `failed`, `task` in the other
    phases. `SpeechSource` gains `mode()`; `NativeSpeechSource` sends `voice_mode`, and `WebSpeechSource` does
    nothing, so that off macOS the web source runs only in `prompt` as today. In `task` mode text neither
    fills the entry nor submits. A final text fills the entry without submitting in `done` and `failed`. The
    same rule for `prompt` with Cloud voice on comes in S2c, with the model path that starts the task. With
    Cloud voice on, `Controller` sends `voice_phase` on each phase change and once when Cloud voice turns on,
    and `Controller.spoken()` ignores a `voice_request` outside `prompt`. `Settings` in `src/settings/api.ts`
    gains `listenDuringTasks` and `listeningLanguage`; `preferencesIn` and `chosenIn` in `overlayState.ts`
    pass `listenDuringTasks` to the bar, and `main.ts` (`:72-82`) passes it to `VoiceLink`. With "Listen
    during tasks" off, the source runs only in `prompt`, as today.

#### 10a. `src/core/overlayState.ts`, `src/core/shortcutRouter.ts`, `src/ui/panelKeys.ts`, `tests/overlayState.test.ts`, `tests/shortcutRouter.test.ts` (Modify)

*   **Type / Scope**: overlay state.
*   **Proposed Changes**: `reduceHeard` fills the draft in `prompt`, `done` and `failed` while the mic switch
    is on. The overlay state records `voicePausedAt` from the `paused` event's `voice` field, and
    `routeShortcut(action, state, now)` returns no intent for the pause key within 2 s of it; its callers
    (`main.ts:109`, `controller.ts:42`, `panelKeys.ts:59`) pass the time. Tests: a heard text in `done` and
    `failed` fills the draft and does not submit; the pause key gives nothing at 1 s after a voice pause and
    `resume` at 3 s, and `resume` at once after a hand pause.

#### 11. `tests/voice.test.ts` (Modify)

*   **Type / Scope**: vitest.
*   **Proposed Changes**: with "Listen during tasks" on, the source runs across phase changes and stops only
    on `idle`; with it off, it runs only in `prompt`; no submit in `task` mode; mode switches when the phase
    changes.

#### 11a. `src/settings/settingsView.ts`, `src-tauri/src/settings.rs`, `tests/settingsView.test.ts` (Modify)

*   **Type / Scope**: settings.
*   **Proposed Changes**: the `listeningLanguage` field (`system`, `en-US`, `zh-CN`; default `system`) and a
    "Listening language" choice under Voice; the `listenDuringTasks` field, default `false`, and its "Listen
    during tasks" switch under Voice, sent to the overlay with the other settings. `voice_status` also reads
    the listening language from settings for its availability check. `src/main.ts` stops passing
    `navigator.language` at both call sites (lines 48 and 148), because Rust reads the setting.
    `WebSpeechSource` (`src/ui/voice.ts:139`) is used only where the Tauri voice module is not, and keeps
    `navigator.language`. The existing older-version test (`settings.rs:193`) is extended: a v0.2.0 file loads
    with the new fields at their defaults. Settings shows "Stop words work in English and Mandarin" when
    "follow macOS" gives another language (G12).

#### 11b. `bridge/openskydive_bridge/arbiter.py`, `authorizer.py`, `jiuwen_agent.py` and `bridge/tests/test_arbiter.py` (Modify)

*   **Type / Scope**: arbiter.
*   **Proposed Changes**: the listen hold from the Technical Plan: a `_not_listening` event,
    `listen(running)`, `unlisten()`, `admit` waiting on it and on `_free`, a new `admit_free()` that waits on
    `_free` only and that `Authorizer.admitted()` (`authorizer.py:496`) calls, `listen()` doing nothing
    without a run, a `listening` property, a `plan_epoch` counter raised by every pause and stop and by
    `unlisten()` when the hold delayed a waiting step, `Authorizer.plan_holds` and `JiuwenAgent.plan_holds`
    returning it, as properties like `Authorizer.holds` (`authorizer.py:500-503`), so that `JiuwenAgent._part`
    returns the value, `plan_holds` added to `AUTHORIZER_PARTS`, `RunPlanTool` given a watch whose `holds()`
    returns `plan_holds()` and whose `steered()` calls the agent's (in place of `lambda: self`,
    `jiuwen_agent.py:244`, so that all of `plan_runner.py`'s reads at `:203`, `:469`, `:476` and `:478` see
    it), `ToolkitDesktop` built with `holds=plan_holds` (`plan_runner.py` unchanged), `VOICE_PRIORITY` (35)
    for voice pauses and resumes, `voice_pause(reason)`, a `voice` field on `paused` (true for a signal at
    `VOICE_PRIORITY`), a stronger pause replacing a weaker one (with `signal()` returning `True`, `paused`
    sent again with `voice: false`, and `epoch` and `plan_epoch` unchanged), and `begin()` setting
    `_not_listening`. `voice_soft_hold` and `VOICE_SOFT` stay until S2c item 12 removes them with their last
    caller in PR 171's `session.py`. Tests: every pause source and `stop` during a listen hold; `held()` does
    not fire on `listen()`; no `paused` event; `unlisten()` leaves a pause in force; `begin()` during a listen
    hold admits the first step; a `run_plan` step that waited out a hold returns `HELD` and `_boundary` reads
    the tree again; a repeated-click agreement survives a hold; a voice resume after `user_input` during a
    voice pause is refused; a resume during a listen hold keeps `admit` waiting. These tests are written first
    and fail on `claude/live-port`.

#### 11c. `bridge/openskydive_bridge/session.py` and `bridge/tests/test_session.py` (Modify)

*   **Type / Scope**: bridge handlers for the reflex path (S2b).
*   **Proposed Changes**: a `voice_stop_word` handler that, when a task runs, calls `voice_pause` at
    `VOICE_PRIORITY` with the reason "Paused: heard '<word>'" (and "Press Resume to go on." with Cloud voice
    off), and needs no speech model; a `voice_phase` handler that stores the overlay phase. `voice_speech` and
    `voice_audio` lines are accepted and ignored until S2c. Tests, written first: a stop word during a task
    pauses it with `paused` `voice: true`; a voice resume after `user_input` is refused; `voice_phase` stores
    the phase.

#### 12. `bridge/openskydive_bridge/session.py`, `live_voice.py`, `live_gemini.py` and `live_port.py` (Modify)

*   **Type / Scope**: bridge.
*   **Proposed Changes**: `voice_speech` `start` calls `LiveVoice.speech_start`, which calls
    `Arbiter.listen()` through `VoiceHands`; `end` calls `LiveVoice.speech_end`. `LiveVoice` runs its
    connection, sends and reply reading in one background task with a queue of at most 1,500 audio frames (30
    s); the handlers enqueue and return, and never await the network (Technical Plan, "The bridge's command
    loop"). `LiveVoice` implements the state table, the attribution rule and the intent rules of "Turn
    handling": the chain state, the open replies with their cut and checkpoint kinds, the connection
    generation, the steer batch bound to its run, the 5 s timer, the close at the 30 s `reply_timeout`, and
    the 60 s cap per hold window. The audio queue holds at most 1,500 frames; speech start and end go on a
    separate queue with no bound, so that they are never dropped. The state and timers change only in
    synchronous code on the event loop (`loop.call_later`); the background task does only network I/O.
    `live_gemini.py`'s `events_of` and `live_port.py`'s `LiveEvent` gain the `interrupted` kind from
    `serverContent.interrupted`. `session._watch` also signals `user_input` while a voice pause is in force
    (in `act` mode with no confirmation open, as today). `turn_off` runs on the background task. A voice
    `resume` that `Arbiter.signal` refuses is answered "not done: paused by the person". Voice `start_task` is
    refused outside the stored `prompt` phase. In `prompt` with Cloud voice on, a final recogniser text fills
    the entry and does not submit (G13; `src/ui/voice.ts`). `VoiceHands` gets `listen` and `unlisten` in place
    of `soft_hold` and `release_soft_hold`, and `voice_soft_hold` and `VOICE_SOFT` are removed from
    `arbiter.py` with their last caller. `README.md` gains the "What leaves your computer" rows for microphone
    audio, including other people's voices in the room, and `docs/live-voice.md` loses "It has no microphone".
    `LiveVoice` calls `unlisten()` through `VoiceHands` where the table clears the hold, in place of
    `release_soft_hold`. `voice_audio` calls `LiveVoice.audio`.  `VoiceHands.pause` becomes a plain
    `voice_pause`, and `VoiceHands` sends voice pauses and resumes at `VOICE_PRIORITY`.

#### 13. `bridge/tests/test_live_voice.py` (Modify)

*   **Type / Scope**: pytest with the fake backend.
*   **Proposed Changes**: G2 (zero input events between speech start and the resolved intent), G7 (sentences
    addressed to nobody start nothing and cancel no call), a `stop` and a `pause` taking effect while the
    backend's `open()` never returns, one test per row of the "Turn handling" table, and these sequences: a
    `steer` from a cut reply that reaches the agent in the chain's one delivery; a `pause` from a cut reply
    that still pauses; a `resume` from a cut reply that is refused; two `steer` calls after the timeout that
    cause one preemption; a second utterance longer than 5 s during which the first utterance's timer does not
    fire; the stop word pausing with Cloud voice off; a stop word during speech still paused after the turn
    ends; a `stop` right after `set_live_voice` off that takes effect while `close()` waits; a voice
    `start_task` refused after `voice_phase` `done`; zero time held with Cloud voice off; G13 with the fake
    backend. PR 171's `test_speaking_holds_the_hands_until_the_reply_and_lets_go_without_a_pause` asserts
    `arbiter.paused` during speech; it is rewritten to assert that no step is admitted during speech and that
    the arbiter is not paused. The new assertion checks the hold's guarantee: no step is admitted during
    speech.

#### 14. `qa/replay/live_voice.py` and `.github/workflows/tests.yml` (Modify)

*   **Type / Scope**: replay driver, model selection.
*   **Proposed Changes**: `--backend <name>` picks a `LiveBackend` class from a name table in the script
    (`gemini` and `fake` today); PR 171's four WAV arguments (`required=True`) become optional when
    `--criteria` is given; `--criteria` replays every clip in `qa/voice-clips/manifest.json` (20 times for the
    M2 clips), measures M1 to M4, reads M5's cost from the run's `spent_usd`, and prints one row per criterion
    with pass or fail. The backend's key is read from the environment and never printed. `tests.yml` gains a
    step that runs `--fake --criteria` in the bridge job. With a real backend it runs only when the person
    asks (AGENTS.md); the colleague who tests models in China runs it on their own machine with their own key.

### S3: Preemption (G4)

#### 1. `bridge/openskydive_bridge/jiuwen_agent.py` (Modify)

*   **Type / Scope**: Jiuwen agent.
*   **Proposed Changes**: `JiuwenAgent.run` already re-invokes with the same `conversation_id` while steering
    is left (`jiuwen_agent.py:164-167`, `Steering.take`, `steering.py:42-67`), and `Steering.push` already
    stores the instruction. S3 adds only the preemption: `steer(text)` pushes the instruction and, when a
    model call is in flight and no tool call is running, cancels that model call; the existing loop then
    re-invokes. The agent knows a tool call is running from its tool wrapper (`_gated`,
    `jiuwen_agent.py:293-320`), which sets a flag for the call's duration. The cancelled invoke raises a
    `Preempted` error that `run` catches before its `CancelledError` path, so that it does not log `stopped`
    or clear the bar. If S0 spike 1 failed, the result of the cancelled call is discarded before its tool
    runs.

#### 2. `bridge/openskydive_bridge/live_voice.py` (Modify)

*   **Type / Scope**: voice rules.
*   **Proposed Changes**: the delivered steer batch (built in S2 item 12) calls `JiuwenAgent.steer` once,
    which preempts as in item 1.

#### 3. `bridge/tests/test_jiuwen_agent.py`, `bridge/tests/test_live_voice.py` (Modify)

*   **Type / Scope**: pytest.
*   **Proposed Changes**: one cancelled call and one new call for three steers in one utterance; a running
    tool call is not cut; history is intact after the re-invoke (with the stand-in from
    `bridge/tests/jiuwen_stand_ins.py`); a step parked at `admit` during a listen hold, then a steer, then
    `unlisten()`, sends zero input events and returns `STEERED_NOTE`.

### S4: Early start (G11)

#### 1. `protocol/fixtures.jsonl`, `bridge/openskydive_bridge/protocol.py`, `src/core/protocol.ts` (Modify)

*   **Type / Scope**: protocol.
*   **Proposed Changes**: the optional `early_start` field on `set_live_voice`, and the `partial` state of
    `voice_speech` with its `text` field.

#### 2. `bridge/openskydive_bridge/live_port.py` (Modify)

*   **Type / Scope**: model interface.
*   **Proposed Changes**: the `not_yet` intent and its tool entry; `LiveBackend.checkpoint()`; the
    instructions text lists the three cases for `not_yet`. The `read_result` intent (no arguments) and its
    tool entry are added in S5 item 4.

#### 3. `bridge/openskydive_bridge/live_gemini.py` (Modify)

*   **Type / Scope**: Gemini backend.
*   **Proposed Changes**: `checkpoint()` as S0 spike 2 decided: a reply request inside the open turn, or close
    and reopen the turn.

#### 4. `bridge/openskydive_bridge/live_voice.py` and `bridge/openskydive_bridge/session.py` (Modify)

*   **Type / Scope**: voice rules.
*   **Proposed Changes**: while "Start while I speak" is on and no task runs, a checkpoint every three new
    words of partial text. A `start_task` or `not_yet` call is accepted in a checkpoint reply, and any other
    is dropped and logged; checkpoint reply audio is dropped and never played. After an early start the rest
    of the utterance sets no listen hold, and the reply at speech end may `steer`. `session.py` holds back a
    run's `done` while the utterance that started it is open, until its reply ends or its 5 s timer fires, and
    then delivers a `steer` from that reply as a follow-up on the same task (Early start, first list, item 4).
    `README.md` gains the row for partial text sent at checkpoints.

#### 5. `src-tauri/src/voice/mod.rs` (Modify)

*   **Type / Scope**: Rust voice module.
*   **Proposed Changes**: when the last `voice_mode` named `prompt`, with "Start while I speak" and Cloud
    voice on, each time the partial text grows by three words (four Han characters in Mandarin) it is sent as
    a `voice_speech` line with `state` `partial` and the text.

#### 6. `src/ui/view.ts`, `src/core/overlayState.ts`, `src/core/intent.ts`, `src/ui/controller.ts`, `src-tauri/src/app.rs`, `tests/view.test.ts` (Modify)

*   **Type / Scope**: settings and panel.
*   **Proposed Changes**: the "Start while I speak" switch in the panel beside PR 171's Cloud voice switch,
    greyed out while Cloud voice is off, with a toggle intent in `intent.ts` and state in `overlayState.ts`;
    it is not stored. `Controller` sends its value as `set_live_voice.early_start`, and the shell reads that
    field from the line it forwards into the voice module.

#### 7. `bridge/tests/test_live_voice.py` (Modify)

*   **Type / Scope**: pytest with a fake backend that answers checkpoints from a script.
*   **Proposed Changes**: the three G11 pass conditions; a `steer` in a checkpoint reply is dropped; an
    early-started run that finishes before speech end gets the `steer` as a follow-up and sends `done` once.
    `FakeBackend` and the replay's `ScriptedModel` gain `checkpoint()`.

### S5: Spoken replies and barge-in (G6)

#### 1. `protocol/fixtures.jsonl`, `bridge/openskydive_bridge/protocol.py`, `src/core/protocol.ts` (Modify)

*   **Type / Scope**: protocol.
*   **Proposed Changes**: the optional `speak_replies` field on `set_live_voice`, the `over_playback` field on
    `voice_speech` `start`, and the `voice_reply_audio` and `voice_read_aloud` events, each in
    `protocol/fixtures.jsonl` first.

#### 2. `src-tauri/src/voice/speaker.rs` (Create)

*   **Type / Scope**: Rust module.
*   **Proposed Changes**: a player node on the engine that `macos.rs` opens for the microphone, with voice
    processing on the input node while "Speak replies" is on, a queue of at most 120 s of audio, and `cut()`.
    When the queue is full, new audio is dropped and the drop is logged. Ears speech start calls `cut()`.
    Closing the engine stops playback. The speaker tells Ears whether a reply or a read-aloud is playing, or a
    read-aloud ended less than 1 s ago; Ears puts that in `over_playback` on each speech start.
    `read_aloud(text)` renders, in the listening language, the text with `AVSpeechSynthesizer.write` into
    buffers and queues them on the same player node. While playback runs, Ears uses a threshold 10 dB higher
    if the echo fallback is on. The fallback is a constant, `ECHO_FALLBACK`, in `speaker.rs` and in
    `live_voice.py`, both set in S5 from spike 4's result. Unit tests check the 200 ms bound with a stand-in
    output.

#### 3. `src-tauri/src/app.rs` (Modify)

*   **Type / Scope**: Tauri shell.
*   **Proposed Changes**: bridge `voice_reply_audio` and `voice_read_aloud` lines go to the speaker and are
    handled before `hub.relay` (`app.rs:1454`), in the same way as `handle_key_line` (`app.rs:483`), so that
    they reach neither the web view nor MCP clients.

#### 4. `bridge/openskydive_bridge/live_voice.py` and `bridge/openskydive_bridge/session.py` (Modify)

*   **Type / Scope**: bridge.
*   **Proposed Changes**: buffer each reply's backend `audio` events until its first intent call, then forward
    them as `voice_reply_audio` when "Speak replies" is on; drop the buffer at a `turn_done` with no intent;
    stop forwarding the current reply on `voice_speech` `start`; call `note()` with only "finished", "failed"
    or "asks a question" when a task ends or asks; accept `read_result` in the reply to an utterance and send
    the latest summary as `voice_read_aloud`. The summary comes from a new `VoiceHands.summary()`, which
    returns the session's last `done` or `failed` summary. `voice_read_aloud` has no `language` field: Rust
    reads the listening language. During read-aloud playback and for 1 s after it, accept only `stop` and
    `pause` from a reply to an utterance that started then. With the echo fallback on, refuse every intent
    from a reply to an utterance that overlapped playback. The playback state comes from `over_playback`.
    `live_port.py` gains the `read_result` intent and its tool entry.

#### 5. `src/ui/view.ts`, `src/core/overlayState.ts`, `src/core/intent.ts`, `src/ui/controller.ts`, `src-tauri/src/app.rs`, `tests/view.test.ts` (Modify)

*   **Type / Scope**: settings and panel.
*   **Proposed Changes**: the "Speak replies" switch in the panel beside Cloud voice, not stored, greyed out
    while "Listen during tasks" is off. `Controller` sends its value as `set_live_voice.speak_replies`, and
    the shell reads that field from the line it forwards to turn voice processing on or off.

#### 6. `bridge/tests/test_live_voice.py` (Modify)

*   **Type / Scope**: pytest.
*   **Proposed Changes**: audio forwarded only with "Speak replies" on; forwarding stops on speech start; a
    note asks for no intent and contains no task text; `read_result` sends `voice_read_aloud`; with the echo
    fallback on, an intent from a reply to an utterance that overlapped playback is refused; `over_playback`
    is `reply` or `read_aloud` for a speech start during playback, `read_aloud` within 1 s after a read-aloud,
    and `none` otherwise.

### S6: Measurements, documentation and human QA

#### 1. `src-tauri/tests/stop_words_live.rs` (Create) and `qa/replay/live_voice.py` (Modify)

*   **Type / Scope**: measurements on a Mac.
*   **Proposed Changes**: an ignored Rust integration test, run with `cargo test --test stop_words_live --
    --ignored` on a Mac, opens `MacVoice` with `OPENSKYDIVE_VOICE_WAV` set to each stop clip, 20 times at each
    babble level, and counts stop-word matches (R5's evidence; no model and no network; not in CI, because it
    needs the on-device recogniser). The replay records the times for G2, G4 and G11 per clip on the chosen
    model and adds them to the table from S2 item 14; with a real model it runs only when the person asks.

#### 2. `qa/voice-zh/human-script.md` (Create, from the video-analysis branch)

*   **Type / Scope**: human QA script.
*   **Proposed Changes**: the existing 26 cases, plus H1 to H14 from the Test plan in a new section. I1, I5
    and A5 point to H1, H3 and H5.

#### 3. `docs/live-voice.md` (Modify)

*   **Type / Scope**: user documentation.
*   **Proposed Changes**: the microphone in every phase, stop words, early start, spoken replies, the
    switches, and the measured times from item 1.

#### 4. `README.md` (Modify)

*   **Type / Scope**: user documentation.
*   **Proposed Changes**: "What leaves your computer" is checked against the Technical Plan's table; S2c item
    12 and S4 item 4 added its rows in the step that starts each flow.

#### 5. `CONTRIBUTING.md` (Modify)

*   **Type / Scope**: contributor documentation.
*   **Proposed Changes**: the test table names `qa/voice-clips/make_clips.py` and the voice replay.

### Verification Plan

*   **Build**: `npx tsc --noEmit`, and the Rust build through `scripts/test.sh`, which creates `dist/` first.
*   **Unit tests**: `scripts/test.sh`, or the suites in the table in `CONTRIBUTING.md`. Every step lists its
    commands and output in its PR, as AGENTS.md requires.
*   **Size**: each PR follows CONTRIBUTING.md's "Keep it small" rule (under 300 changed lines of code), or
    says in its description why it is larger. S2's three PRs and their estimates are in S2.
*   **Five live demos**: CONTRIBUTING.md requires the five live demos (inbox, calc, form, export, whiteboard)
    to pass on the reviewed head before a code PR is merged (`python3 qa/demo/run_demo.py ...`). This applies
    to S1 to S5.
*   **Safety files**: `git diff --stat <base> -- bridge/openskydive_bridge/gate.py
    bridge/openskydive_bridge/hands_off.py bridge/openskydive_bridge/scope.py` prints nothing. The
    `arbiter.py` diff is limited to the three changes listed in G9, and its tests from S2 item 11b pass.
*   **Replay**: see S2 item 14.
*   **Human live QA**: by a person, on the release that contains each step: H8 after S1; H1, H1b, H2, H7, H9,
    H10, H11, H12, H13 and H14 after S2; H3 after S3; H4 and H6 after S4; H5 after S5; then all of them after
    S5. Until S6 item 2 commits `qa/voice-zh/human-script.md`, QA results use the result template in that file
    on branch `claude/video-analysis-testing-361bc2`.

--------------------------------------------------------------------------------

## Appendix: Reference video timeline

From the video analysis made for this design. Lines addressed to the agent are given by their English meaning.
"Voice" marks the four rows that G8 covers.

| # | Time | What the person asked | What the reference agent did | Voice |
| --- | --- | --- | --- | --- |
| 1 | 0:00 to 0:11 | Open the prototype in Downloads, analyse it and suggest improvements | Accepted a long Mandarin sentence | |
| 2 | 0:11 to 0:34 | A spoken correction of a misheard word | Searched again after the correction | |
| 3 | 0:34 to 0:55 | "The prototype is in Downloads, not in this project" | Found the file through Finder on the second attempt | |
| 4 | 0:55 to 1:20 | (none) | Clicked through the prototype's pages | |
| 5 | 1:20 to 1:45 | "Stop a moment, look at this; is this prototype reasonable?" | Stopped mid-run and answered in Mandarin | Voice |
| 6 | 1:51 to 2:10 | "Turn the volume up a bit", then "a bit more" | Moved the Control Centre slider | |
| 7 | 2:10 to 2:30 | "Read your conclusion aloud" | Answered that it cannot speak | Voice |
| 8 | 2:36 to 3:02 | "Just change it yourself" | Made a copy and opened it in VS Code | |
| 9 | 3:06 to 3:45 | "Use Antigravity for this, not VS Code" | Changed app mid-run and typed a long prompt there | Voice |
| 10 | 3:45 to 5:08 | (other people talk in the room) | Watched Antigravity and ignored the room talk | Voice |
| 11 | 5:08 to 5:50 | "Check the Codex project; if it is fine, let it continue" | Read the answer and sent a continue request | |
| 12 | 6:10 to 7:45 | "Build a snake game with Codex" | Created a folder and a project, sent the prompt | |
| 13 | 7:45 to 9:30 | (none) | Checked three jobs in turn | |
| 14 | 9:55 | (another agent asks "Allow headless Chrome flow test?") | Not visible whether it clicked | |
| 15 | 10:00 to 10:37 | "Open the snake game and test it" | Opened the results; the video ends first | |

--------------------------------------------------------------------------------

*Drafted with EGM*
