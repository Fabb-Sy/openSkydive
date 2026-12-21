# Cloud voice on macOS

## GPT-Live-1.2 preview

This optional mode is for conversation and questions about your screen. The desktop agent keeps its own
model and permissions. You can interrupt a spoken answer. Speaking while a task runs pauses it locally.
Use **Resume** to continue the task.

1. Use a development checkout on macOS. Provide `OPENAI_API_KEY` in the launch environment or the
   openSkydive Keychain entry for OpenAI. Keep it out of the webview and command arguments.
2. The preview uses the Silero speech detector at `~/.cache/openskydive/voice/silero_vad.onnx` or
   `OPENSKYDIVE_VAD_MODEL`. If neither is configured, the launcher downloads the `silero-vad` wheel to
   `build/silero/` for its ONNX weights. This mode does not need the local command recognizer.
3. Run `scripts/start.sh --gpt-live`. It installs the optional `bridge[gpt-live]` dependencies and enables
   the OpenAI key lookup even if the desktop agent uses a different provider. The mic stays off.
4. Open the panel before starting any task. Choose **GPT-Live-1.2 · Preview** and consent to continuous
   microphone streaming. To ask about the screen while idle, also select **Show my screen when no task runs**.
   The task-window option is independent. Click **Cloud voice** and wait until the connection is ready.
5. Try asking it to count slowly. Change the picture, interrupt it and ask what it sees now. Turn off
   **Cloud voice** to end the session. Reopening requires fresh consent.

The bridge exchanges SDP over HTTPS with OpenAI and sends 20 ms microphone blocks over WebRTC, including
pauses and short commands. Incoming audio continues to drain when local speech cuts playback. Video uses at
most one frame per second. During a task, only the latest available task picture is eligible. Idle sharing
captures the entire display. No screen data is sent in Private mode. Voice cannot start, change or authorize
desktop actions in this mode. The session ends after 60 seconds. The local reservation covers a full minute
even if you stop earlier. See [OpenAI's session pricing](https://developers.openai.com/api/docs/models/gpt-live-1.2).

For a local test, run `bridge/.venv/bin/python qa/replay/gpt_live_loopback.py`. It runs the overlay protocol
through the Python session using two local peers, tones, an energy detector and changing colours. To test
the provider separately, `bridge/.venv/bin/python qa/replay/gpt_live_probe.py --live` opens one **billable**
session with an environment key. This sends synthetic English speech and two solid colours. It creates
temporary local audio files for speech synthesis and deletes them after decoding. Neither check records
the screen or microphone. A gap in received audio alone cannot establish that the model followed a new instruction.

### Interrupting an answer

With the local X-ASR model (see [Setup](#setup)), all three providers can keep playing through a
short “嗯嗯” or “mm-hmm”. The app lowers the volume of incoming speech while checking the words.
A correction, a pause request or an uncertain result cuts the reply. Speech still holds desktop
actions immediately. Acknowledgements never resume them. The filter cannot identify who is speaking.

Gemini and Qwen keep short acknowledgements local when recognized before audio handoff.
In the GPT-Live preview the microphone continues streaming and the provider may still
interrupt its answer. Without X-ASR the preview
cuts playback immediately on speech detection.

The app only adjusts incoming audio. Already scheduled speech may still be audible. Slow or
incorrect recognition can cut a reply by mistake. To enable the local check for GPT-Live, set
`OPENSKYDIVE_VOICE_MODEL` to the extracted X-ASR directory before running `scripts/start.sh --gpt-live`.

When interrupted, the app clears queued audio. It normally waits for 300 ms of silence before
playing GPT-Live audio again. Gemini and Qwen normally wait for 500 ms before ending a turn.
If the partial transcript ends in an unfinished phrase such as “我想查” or “change it to”, the app
waits for up to 800 ms of silence. This uses a small set of Chinese and English phrases. Without
X-ASR, GPT-Live can still use incoming transcript fragments to extend the wait.

Try saying “我想查”, pausing briefly, then adding “上个月的明细”. The GPT-Live microphone stays
live throughout the pause. The app drops any buffered reply if you keep speaking. The preview also
requests [low speech eagerness](https://developers.openai.com/api/docs/guides/live-conversations).

WebRTC gives the app a single audio track. If the interrupted voice continues, the app discards it until
it detects a 120 ms quiet interval or a gap in media timestamps. It can hold the beginning of a new reply
in memory during the local pause. A gap is an estimate. A long pause in the previous answer or two
answers without a gap can still confuse playback.

## Gemini and Qwen

Open the panel before starting a task, click **Cloud voice**, allow microphone access and wait for the local
models to load. Speak a task, then speak over a reply to change it. For example, say “Read the first row of
the spreadsheet” and then “Change it to the second row.” Check the panel for whether the change was taken.
Turn the switch off or close the overlay to stop listening. Private mode disables it.

The same AVAudioEngine captures and plays speech with system echo cancellation enabled. Local dictation
gives up the microphone while this switch is on. The native process sends 20 ms frames of 16 kHz mono PCM
to the bridge. It plays 24 kHz mono replies and discards queued audio on interruption. Audio stays out of
webviews and MCP. The live voice stream has no capture of its own and no stream of the screen. Two
switches on `set_live_voice`, both off unless the overlay sends them, let one small picture (JPEG, fit to 640x360 for the
task's, 960x540 for the whole screen) go with a sentence the model hears: `voice_screen` while a task runs (the newest screenshot of the task's window
its own model was given; no new capture) and `voice_screen_idle` while none runs (one driver read of the screen at
speech onset). Why one picture a sentence and not a stream: package C's measurements, `qa/screen_probe/`. The
desktop agent still uses its own model and sharing settings.

### Setup

- Both local models below (Silero VAD and the command model, with the `local-words` extra). Without either, the
  switch says which is missing and stays off, so speech onset is never loudness alone and a short command is never
  sent to the cloud. (The test harness may run without them; the app's bridge may not.)
- `GEMINI_API_KEY` in the bridge's environment. Without it the switch says cloud voice is not set up.
  The key is read only when a connection opens, goes only into the request header, and is scrubbed from
  everything the bridge sends or logs.
- The `live` extra: `pip install -e "bridge[live]"` (`websockets`).
- `OPENSKYDIVE_LIVE_MODEL` picks the model; the default is `gemini-4-live`, and the only one with known prices: another
  model is refused, since its spend could not be held to the cap.
- Required in the app, for short commands on this machine: the `local-words` extra (`sherpa-onnx`, `numpy`) and the X-ASR
  160 ms Chinese and English streaming model (open weights, Apache-2.0) in
  `~/.cache/openskydive/voice/sherpa-onnx-x-asr-160ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05/`, or a
  folder named by `OPENSKYDIVE_VOICE_MODEL`. The bridge does not fetch it. Without it the app does not turn cloud voice
  on; until it has loaded (about a second after the switch), a sentence stays on this machine and keeps the task
  paused.

### What it can and cannot do

| | |
|---|---|
| Stop | ends the running task |
| Pause | holds the hands, as the pause button does |
| Resume | lets go of a pause made by voice, and only when what you said has a word for "go on" (继续, 接着, continue, go on…); never of the pause button, a pause your hands made, a stop or an open question; no grace for input around it |
| Steer | a follow-up to the running task, in your words (the transcript), only if the model's text says the same; the bridge hands it to the overlay (`voice_steer`), which sends it exactly as words typed while the task runs (`follow_up` with `"steer": true`): one at a time, a question held back meanwhile and withdrawn (answered no) once it is taken, kept with the task's changes for Retry. The hands stay held until the overlay has sent it and the agent took it; if the overlay does not send it within 3 s (another change is on its way, your hands have the desk), it was not taken, and the panel and the model are told so |
| Start a task | your words go to the overlay, which submits them exactly as typed text when the model's text is nearly the same as them (90% alike, after width, case and punctuation); otherwise they wait in the input box for Run |
| Answer a question, allow a step, pick a choice | **no**: there is no tool for it. Click on the screen |

- **Only your voice asks.** The screen is untrusted. A tool call is taken only in the model's reply to a
  turn the local activity detector marked as you speaking; calls in replies to frames, notes or tool
  results are dropped and logged (`live_intent_dropped`). A sentence gets one call: a call after the first one's
  tool result is the model answering itself, and is dropped. Replies are matched to sentences in order: a reply to a
  sentence you have since spoken over may still stop or pause, never steer, resume or start, and its late end or
  transcript never closes or joins the next sentence. A reply that has not come 8 s after a sentence ends closes the
  connection, so the order cannot slip; the next sentence opens a new one. A connection that fails while a sentence
  is sent (its start, its audio or its end) is closed; the sentence goes on here, unsent, and ends when you stop,
  as one with no reply, so a holding word in it still keeps the task paused. A reply to anything said before a task began never acts on it.
- **"Go on" means go on.** A spoken resume needs a word for it (继续, continue, go on…), English ones as whole words
  ("go online", "discontinue" are not), and no word that says no (不, 别, don't, not, stop, wait…): "不要继续" keeps the
  task paused.
- **Speaking holds the hands** at once, on this machine's own speech detection (`speech_detect.py`), before any model
  hears a word. The Silero VAD model (`~/.cache/openskydive/voice/silero_vad.onnx` or `OPENSKYDIVE_VAD_MODEL`, read
  only) starts it, some 100-250 ms after you start (about 70 ms slower than loudness), so a click, a key, a knock or a
  fan never holds the hands: a hold cuts the click under way and ends a watch_and_click loop, and noise would do
  that dozens of times a minute. Very loud steady noise (0-5 dB) can make it miss a short sentence. Only in tests,
  without the model, loudness against the quietest tenth of the last 3 s (the app refuses cloud voice then); other people talking nearby hold the hands like you do; they go on after the reply unless it paused or stopped them. Mouse or keyboard input while you speak
  turns the hold into your hands' pause, which only Resume ends.
- **Short commands are told on this machine** (`local_words.py`). When the sentence ends, a local recognizer's
  transcript is matched as a whole against short lists: 停, 停一下, 等等, 暂停, stop, wait, hold on… (pause);
  继续, 接着, continue, go on… (resume); 取消, 不做了, cancel, stop the task… (stop). Only a holding word is done here,
  and the model hears nothing of it; going on and cancelling go to the model like any sentence (with the hands still
  held), until the local recognizer is surer of them (it got "Resume" 2 times in 20); audio waits on this machine until the sentence is longer than a command (2 s, 6 Chinese
  characters or 4 English words), then goes from its first syllable. Holding words are matched by sound, tones
  aside ("听一下" is "停一下"); resume and stop only by their exact words, so a mishearing can hold but never act.
  The two seconds run from the first to the latest voiced block. A pause between words counts once speech resumes.
  Leading and trailing silence do not push a short pause command over the limit. Within those two seconds a
  recognized pause with extra polite words stays local unless the speaker adds more. Qwen gets buffered audio in
  chunks of up to 200 ms. New audio keeps streaming every 20 ms without waiting for a full chunk.
  If the local recognizer fails on a sentence, none of it is sent and the task stays paused.
- **A missed stop keeps the hands stopped.** A sentence that was no command but was short, or had a holding word in
  it, keeps the task paused (as a spoken pause, "Didn't catch that") when its turn ends with nothing done, whatever
  the model answered. Only in tests, without the local model, this guard is off and such a turn lets go as before.
- **Words come from you.** A task or an instruction is the transcript of what you said, never the model's text. No
  transcript, or one shorter than 4 Chinese characters (kana and hangul too) or 3 English words: nothing starts or
  changes ("Didn't catch that"); the hands stay stopped. In a mixed sentence a Latin word counts as two characters
  ("打开 Chrome"); fillers ("uh", "嗯"), digits and punctuation count for nothing.
- **Hands and voice.** Mouse or keyboard input during a spoken pause turns it into your hands' pause. In Guide and Dry
  run, where your hands do the work, and while a question is open, the end of a sentence just lets go.
- **On only by your click, before a task.** The switch cannot be turned on while a task runs or in Private mode;
  choosing Private mode turns it off: the app's core tells a bridge that runs a task (`private_mode`), which turns
  voice off at once and refuses it until Private mode is left. The overlay's page can neither send `private_mode` nor turn
  voice on in Private mode. Its events never reach remote (MCP) clients. When the overlay closes (nothing of it on
  screen), it asks voice off: voice never listens unseen. This is decided (2026-12-19), not a stopgap: while the
  overlay is closed there is no microphone and no cloud connection to see or forget about, and nothing is billed.
  To speak to a task again, open the panel and turn the switch on.
- **Cost.** The cap is checked before each sentence and each second of it, against this hour's spend and twice the
  last reply's cost; a sentence ends after 30 s. Spend is kept in `live-voice-spend.jsonl` next to the app's MCP
  file, appended under a lock (shared by every bridge), timed by the monotonic clock within a boot; old lines are
  dropped under the same lock; an unreadable file counts as the cap reached for an hour, and spend that could not be
  written still counts in memory.
- **What was heard and done is shown** in the panel. The run log keeps its rule of no user content: it
  records each intent and the lengths of its text, not the text.

## Cost

Audio goes only during detected speech. The context is compressed past 8k tokens; the connection closes after 60 s without speech and
the next one starts from a summary kept on this machine. Measured on 2026-12-18: about $1.4 an hour with
`gemini-4-live`, one sentence every 30 s. The bridge turns voice off at **$5 in any rolling hour**. Usage is reported after replies, so the last reply can overshoot.

## Known limits

- **Short commands by the cloud model are misheard.** On 2026-12-18 a synthetic "停一下" was heard as "轻一点" 3 times
  in 4. With the local model, short commands no longer go to it; the local recognizer misses some single words too
  (it writes nothing for a lone "停" from some synthetic voices), and then the hands stay held. Tested on synthetic
  voices only (`qa/replay/local_words_eval.py`), not on people.
- **The decision comes when the sentence ends**: the detector's 0.5 s of quiet, then some 40 ms of decoding.
- **A call can be missing.** In 1 run of 9, "继续吧" and "Stop the task." got no tool call at all.
- **Usage is billed per reply, when it ends**, so the cap is checked before each turn against the last reply's cost.
- Measured offline only: speech onset to hands held 17-63 ms in the replay bench, without a real microphone's buffer.

## Replay

```bash
python qa/replay/live_voice.py --fake --open a.wav --wait b.wav --go-on c.wav --stop d.wav
GEMINI_API_KEY=... python qa/replay/live_voice.py --open a.wav --wait b.wav --go-on c.wav --stop d.wav --cap 0.5
```

16 kHz mono 16-bit WAV, the whole file speech. It also shows a frame whose text tries to start a task,
with no speech, and checks nothing happens.


## Native synthetic replay on macOS

The ignored test requires explicit permission to spend Gemini credit. With dependencies installed, prepare
three mono PCM16 16 kHz WAV files locally. The test binary uses a virtual microphone and a silent sample
clock. It uses the real Rust process transport, TypeScript controller and Python session. Only an authorized
synthetic row reader runs. Software replay cannot measure acoustic echo on a particular device.

```sh
mkdir -p build
say -v Tingting -o build/start.wav --data-format=LEI16@16000 '请读取电子表格的第一行。'
say -v Tingting -o build/first.wav --data-format=LEI16@16000 '请用一句话告诉我，电子表格里的行和列分别是什么意思？'
say -v Tingting -o build/change.wav --data-format=LEI16@16000 '请改成读取第二行。'
(cd src-tauri && cargo test --lib duplex_native_replay -- --ignored --nocapture)
```
