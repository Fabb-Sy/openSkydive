# openSkydive

openSkydive is an open, real-time computer-use loop for macOS: a stream of screen frames goes to a model,
the model decides each mouse action directly from pixels, and the action goes out through a desktop driver.
The first milestone is a click-reaction benchmark: at least 207 correct clicks per minute, at most 277 ms
mean reaction and at least 99% accuracy over 60 seconds, measured by the benchmark page itself.
Voice input and slower intent engines come later.

**Status: early, macOS on Apple silicon only.** What works today: the click loop (`openskydive run click`),
task runs where a cloud planner writes a short plan and a local click model acts on the newest frame
(`openskydive run task`), the screen stream and the benchmark page. The overlay's bridge runs this package
when it is started with `OPENSKYDIVE_AGENT=fast`. It is off by default. The
[root README](../README.md#the-macos-agent-off-by-default) says how to turn it on and what was measured.

## Install

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run openskydive --help
```

The desktop driver ([openjiuwen-computeruse](https://gitcode.com/openJiuwen/computer-use), imported as
`computer_use`) is an optional extra. It needs the Rust 1.85.1 toolchain at install time; without it the
install succeeds but the driver's native backend is unusable.

```bash
rustup toolchain install 1.85.1
uv sync --extra cua
```

## Quick start: carry out a task on screen

From a clone to the first task (macOS, Apple silicon):

```bash
rustup toolchain install 1.85.1                     # once; the driver's tree reader is Rust
uv sync --extra cua --extra planner --extra models
native/build.sh                                     # screen-capture and input-tap helpers
uv run openskydive setup ax-reader                  # builds the tree reader if the install could not
uv run hf download microsoft/GUI-Actor-2B-Qwen2-VL   # once; 4.5 GB
export ANTHROPIC_API_KEY=...                        # or OPENROUTER_API_KEY; in this shell only, never stored
uv run openskydive run task "Compute 12 times 7." --app Calculator
```

Permissions, each granted once in System Settings > Privacy & Security:
Screen Recording to `native/dist/SkydiveCapture.app`, Input Monitoring to
`native/dist/SkydiveInput.app`, Accessibility and Screen Recording to "Jiuwen CUA" (the driver; macOS
asks on its first action). `setup ax-reader` builds the pinned SDK with Rust in a throw-away environment and keeps
only the reader module (`~/Library/Caches/openskydive/ax-read`); reinstalling the SDK itself
would create a new driver runtime that needs the Accessibility grant again.

`openskydive run task "<sentence>"` acts only in one app: `--app NAME` (opened and brought to the
front), `--url URL` or `--dry-page` (a dedicated browser window), or by default the frontmost app
(not the terminal that started it). The first line of output names the scope. When the app has
several windows, the run takes the one the task names. If the task names none, the planner picks
from the window titles alone, and asks when it cannot tell. The run waits for the window to settle,
reads the app's accessibility tree and the newest frame of its window, and asks the planner for a
short plan (`--mode plan`, the default). It carries the plan out step by step and returns to the
planner only when a step fails or the screen is not what the plan expected. `--mode step` asks the
planner for one action at a time. A visual target is resolved with the fast engine (GUI-Actor-2B),
and every action runs through the executor. Element actions must come from the scoped app's own tree; point
actions must fall inside its front window; before every action the window guard checks that the
app's window is frontmost and on top. A risky step asks `Proceed? [y/N]` in the terminal (default
no); a question from the planner is printed and takes one answer line. Esc or any mouse movement
stops at once. Limits: `--max-steps` (15), `--max-plans` (8), `--time-limit` (180 s). Transcript:
`task-runs/<stamp>_task.jsonl` with observe, plan, resolve and execute times per step.
**Privacy:** every step sends the task, the app's accessibility-tree text and a downscaled
screenshot of its window to the model provider (Anthropic, or OpenRouter: see the planner section).

## Click benchmark

```bash
uv run openskydive bench click --duration 60 --seed 1 --label baseline
```

This serves `benchmarks/click/` on `http://127.0.0.1:8765` and prints the URL to open (serving over HTTP
avoids browsers that drop URL parameters on `file://` pages). Options `--grid`, `--size`, `--duration`,
`--seed` and `--label` map onto the page's URL parameters; see [benchmarks/click/README.md](benchmarks/click/README.md)
for their meaning and the exact statistics.

At the end of a run the page puts the result JSON in the window title and offers **Copy result as JSON**.
Save it with:

```bash
pbpaste | uv run openskydive bench record
```

which validates the shape and writes `benchmarks/click/results/<UTC timestamp>_<label>.json`.

## Screen stream

`openskydive.streams.ScreenStream` reads the newest screen frame from a small Swift helper over shared
memory. Build the helper once (Swift 6, macOS 15+), then grant Screen Recording to
`native/dist/SkydiveCapture.app` in System Settings > Privacy & Security; see `native/README.md`.

```bash
native/build.sh
```

Tests that need live capture are skipped unless the helper is built and granted.

## Executor

`openskydive.executor` is the only component that touches the desktop driver. An engine proposes a click
(`Proposal`: a pixel in a frame, the frame's region/scale/sequence/timestamps, a confidence and the
executor's `epoch`); the `Executor` converts it to a screen point, applies the `Rules` (allowed region,
time limit, maximum click rate, minimum confidence) and clicks through `CuaDriver` (one `computer_use`
session, agent pointer off). At most one proposal waits while a click is in flight; a newer one replaces
it. `guard(executor)` starts a listen-only event tap (`native/dist/SkydiveInput.app`, needs Input
Monitoring) and stops the run on user mouse input or Esc; our own clicks are recognised by the event's
source pid (the driver process). Try it without the driver:

```bash
uv run openskydive executor dry-run --count 5
```

## Model-decided run (the loop)

```bash
uv sync --extra cua --extra models
uv run openskydive run click --engine gui-actor --grid 16 --duration 60 --label gui-actor-448-grid16
```

Opens the benchmark in a separate Chrome `--app` window, captures only the canvas, and runs
`openskydive/loop`: each new frame the change gate passes goes to the engine with the instruction
"click the blue square", and the answer goes to the executor. A frame from before or during the
last click is not used. If no newer frame arrives, the newest one is used once the screen has been
still for 45 ms (`Proposal.valid_ns`). Before every click, and every 50 ms, a window guard checks
that the Chrome window is frontmost and topmost over the canvas; otherwise the run stops. Keep
hands off the mouse: any user mouse movement or Esc stops the run. Saved under
`benchmarks/click/results/`: the page's own result `<stamp>_<label>.json`, `.telemetry.jsonl`
(one record per engine call), `.frames.jsonl` (gate decision per frame), `.run.json` (settings,
stop report) and, with `--save-frames N`, the first N decided frames with the answer marked.
`--dry-run` uses a fake driver and records nothing. The test-only scripted engine lives in
`tests/loop/` and cannot be selected.

## Planner (task sentence to actions)

`openskydive/planner` turns one task sentence into `Action`s (`openskydive/actions.py`), one per
step: observe, ask a cloud model for the next step, resolve a visual target, execute, repeat.

**Privacy: when the planner runs, every step sends the task, the accessibility-tree text of the
observed app and a downscaled screenshot of its window to the model provider (Anthropic by default,
or OpenRouter / another endpoint, below).** It prints one line naming the provider at start-up. Nothing else leaves the machine; transcripts keep only sizes and hashes.

```bash
uv sync --extra cua --extra planner
export ANTHROPIC_API_KEY=...        # in the shell that runs the command; never stored by openSkydive
uv run python -m openskydive.planner.dry --model claude-sonnet-5-5   # or claude-haiku-5-5
```

**Provider.** Anthropic direct when `ANTHROPIC_API_KEY` is set. With only `OPENROUTER_API_KEY` set,
the planner goes through OpenRouter (`https://openrouter.ai/api/v1`, OpenAI chat-completions format)
with the same Sonnet, `anthropic/claude-sonnet-5.5` (`claude-haiku-5-5` maps to
`anthropic/claude-haiku-5.5`). The bridge's variables choose explicitly: `OPENSKYDIVE_PROVIDER`
(`anthropic`, `openrouter`, `openai`, `google`, `ollama`, `lmstudio`, `custom`), `OPENSKYDIVE_MODEL`
(the provider's own model id; overrides `--model`), and for `custom` `OPENSKYDIVE_API_BASE` plus an
optional `OPENSKYDIVE_API_KEY`. Keys are only read from the environment at call time.

The dry run serves a test page on 127.0.0.1, opens it in Safari, and runs three tasks with a fake
executor that changes the page's state instead of sending input. Without the key it only measures
the observation.

- Observation: the driver's tree text for one app, trimmed (secondary actions, help, native and
  read notes dropped; capped at 6000 characters) plus the window downscaled to at most 1024 px.
  The model sees and answers the driver's element numbers; the planner hands the executor
  `"<app selector>#<number>"` (selector from the tree header), valid only in the driver session
  that read it, so observe through the executor's own `Computer`. Measured:
  Calculator 1.7 k raw / 0.65 k trimmed (41 elements), the test page in Safari 2.6 k / 1.5 k (53),
  a Finder window 5.0 k / 3.7 k (101); one tree read 140-450 ms.
- The screenshot goes on every step by default (`screenshot="thin"` sends it only below 8
  elements): the test page has a rich tree (53 elements) yet its canvas control is absent from it,
  so a thin-tree rule would hide exactly the targets that need pixels. At 1024 px it costs about as
  many tokens as the trimmed tree.
- Live dry run (2026-12-15, claude-sonnet-5-5, effort low, three tasks, 9 steps): all correct
  (element for the form, list and Submit with `risky` set on Submit; `target` for the canvas star;
  `ask` for the password login). Planning latency median 2.8 s per step (2.1-4.0 s; the first
  uncached call 6.5 s); per step about 1.35 k uncached input tokens plus 1.48 k cached (system
  prompt and tool), about 270 output tokens.
- One strict tool, `act`, with the planner-settable `Action` fields; replies are validated against
  the observation (no invented element numbers) and retried once, then become `ask`. Typing into a
  secure text field becomes `ask`.

## Stage timing

`openskydive.telemetry.CycleTimer` records monotonic timestamps for the stages of one click cycle
(`frame_captured`, `frame_received`, `decision_made`, `action_sent`, `action_acked`) and appends one JSON
line per cycle. Summarise a file with:

```bash
uv run openskydive telemetry summary cycles.jsonl
```

## Tests

```bash
uv run pytest
```

This also runs the benchmark page's own logic check (`benchmarks/click/check_logic.mjs`) when Node is on
`PATH`, and skips it with a message otherwise.

## License

Apache-2.0, as the rest of this repository ([LICENSE](../LICENSE)). Two files are written after
Microsoft's GUI-Actor (MIT): see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The click model's
weights are not part of this repository.
