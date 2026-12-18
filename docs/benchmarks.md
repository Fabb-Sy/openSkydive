# Benchmarks

The tests in this repository that measure how fast and how well openSkydive works on a real desktop. For each one:
what it measures, how to run it, and its latest recorded result. Every number is bound to the commit it ran on, the
machine and the model. A number not measured is not given. Raw results and recordings are not kept in the repository.

| Test | Where | What it measures | macOS | Windows | Linux |
|---|---|---|---|---|---|
| Blue-square click benchmark | [`qa/live/click_bench/`](../qa/live/click_bench/) | hits a minute, reaction time and accuracy: through the app with a cloud model, or the local model's area mode alone | yes | yes | yes, under X11 |
| Local model desktop checks | [`qa/local-model/`](../qa/local-model/README.md) | the local model's window reading, locating and `watch_and_click`, and when it must stop | yes | no | no |
| Live tasks (calculator, form) | [`qa/live/`](../qa/live/README.md) | small real tasks against a baseline, classic agent (`default`) and jiuwen agent | yes | no | no |
| Comparison demo | [`qa/demo/`](../qa/demo/README.md) | the same tasks on the classic agent, the jiuwen agent and jiuwen with the local model | yes | yes | yes |
| Replay bench | [`qa/replay/`](../qa/replay/README.md) | the area loop on replayed screens, and how fast a pause from a voice stops it; draws each run's clock row. No desktop, driver or cloud model | yes | not run yet | not run yet |

All of them except the replay bench take the mouse and the front window while they run: keep your hands off the desk. Each one has a
`--dry-run` or self-test that touches nothing on the desktop.

## Blue-square click benchmark

**What it measures.** [`click_benchmark.html`](../qa/live/click_bench/click_benchmark.html) lights one cell of a
16×16 grid at a time; the page itself counts correct clicks, misses and the time from each new target to its
click. [`rerun.py`](../qa/live/click_bench/rerun.py) drives main's own parts against it: `--mode area` is the
product path (`watch_and_click` in area mode, the local model GUI-Actor-2B, the driver's clicks); `--mode lower`
is the thinnest loop on the same parts. No cloud model is called.

**Before you run it.**

1. A Mac with Apple Silicon, and the bridge's venv with the MLX backend and the GUI-Actor-2B weights
   (about 4.5 GB; you download them yourself, at the pinned revision):
   [docs/local-model.md](local-model.md), sections 1 and 2.
2. The screen stream, built from source and given Screen Recording:
   [docs/local-model.md, The screen stream](local-model.md#the-screen-stream-macos). It is a small native
   program that keeps the newest frame of the window in shared memory for the local model; it records nothing.
   Without it each look asks the driver for a picture (0.2–0.6 s), too late to click on, and the area mode
   stops with `too_slow`.
3. The driver installed and given Accessibility and Screen Recording, as for the app.

**How to run it.**

```sh
bridge/.venv/bin/python qa/live/click_bench/rerun.py --self-check     # no desktop
bridge/.venv/bin/python qa/live/click_bench/rerun.py --mode area --area-stream on --pointer off --seed 1 --out result.json
```

Pass `--pointer off`: with the driver's pointer overlay on, clicks are much slower (in one run 43 of 105 clicks
took over 300 ms, against 0 with it off).

**Two ways to run it.** The numbers below come in two kinds that are not compared with each other:

- **Through the app**: the app is started as a person would, the task sentence is typed into its bar, and a
  cloud model (Claude Haiku 5.5 through OpenRouter) plans the run and calls the tools. This is what a person gets.
  The harness that drives the app this way is not in the repository yet.
- **Script-driven**: `rerun.py --mode area` calls the area loop directly. No cloud model, no app planning; it is
  the ceiling of the local loop on that machine.

Through the app, two agent loops were measured:

- **Classic loop**: the agent the app used with no `OPENSKYDIVE_AGENT` at the time of these runs (#160, still open, proposes
  making jiuwen the default and naming this one `OPENSKYDIVE_AGENT=classic`). The cloud model looks at the screen and clicks once per answer.
- **jiuwen loop with the local model**: `OPENSKYDIVE_AGENT=jiuwen` with the local model loaded. The cloud model
  calls `watch_and_click` in area mode once; the local model finds and clicks each target.

**Latest result through the app** (2026-12-18; grid 16, 640 px, seed 1, 60 s; every run 100% accurate, 0 misses;
cost is the cloud model only):

| Platform | Commit | Loop | Hits a minute, each run | Cloud requests a run | Reaction median | Cloud cost a run |
|---|---|---|---|---|---|---|
| macOS | `817a06f` | classic | 15, 15, 11 | 19, 19, 26 | 3.6–4.9 s | $0.059–0.075 (median $0.068) |
| macOS | `817a06f` | classic, task says not to write a script | 10, 12, 11 | 25, 27, 26 | 4.8–5.3 s | $0.073–0.079 (median $0.074) |
| macOS | `817a06f` | jiuwen + local model | 140, 138, 139 | 3, 2, 2 | 417–418 ms | $0.0045–0.0070 (median $0.0045) |
| Linux | `41b9dda` | classic | 12, 11, 13 | 18, 18, 17 | 4.3–4.4 s | $0.056–0.058 |
| Linux | `41b9dda` | jiuwen + local model | 199, 201, 221 | 6, 6, 5 | 144–161 ms | $0.013–0.016 |
| Windows | `9ad77b2` | classic | 16 (1 run) | 20 | not recorded | about $0.05 (estimated) |
| Windows | `a9370b0` (#156) + #147, both now on main | jiuwen + local model | 139, 138, 139 | 6, 8, 5 | 314 ms | $0.012–0.022 |

Machines and models:

- macOS: MacBook Air, Apple M5, 32 GB, macOS 26.6; debug build of the app and screen stream helper; local model
  GUI-Actor-2B on MLX.
- Linux: NVIDIA DGX Spark (GB10), Ubuntu 24.04.4 aarch64, Xvfb and openbox; GUI-Actor-2B on torch.
- Windows: a cloud server with an NVIDIA A100 80 GB, Windows Server 2025; GUI-Actor-2B on torch with CUDA.
- Cloud model on every platform: `anthropic/claude-haiku-5.5` through OpenRouter.

Per hit, the jiuwen loop costs about $0.00003 of cloud model on macOS, against about $0.0045 for the classic loop.

**Script-driven** (`rerun.py --mode area --area-stream on`, 60 s, no cloud model; every run 0 misses):

| Platform | Commit | Hits a minute | Reaction median | Notes |
|---|---|---|---|---|
| macOS | `8f06ce1` (2026-12-17) | 142 | 405.1 ms | seed 1, `--pointer off`, MLX, input side 448; 0 of 144 clicks over 300 ms |
| Linux | `70d0717`, `817a06f` | 217–223 | not recorded | seed 28 (not seed 1), window off or against the screen edge |
| Windows | `a9370b0` (#156) + #147 | 129, 131, 129 | 438–440 ms | seed 1; the third run ended at 56.7 s with `too_slow` |

**Limits of these numbers.**

- The platforms ran a different number of times: the classic loop once on Windows, three times on macOS and Linux.
- On Linux, a build from before #143–#146 were merged (`6152c85`) gave the jiuwen loop 228, 231 and 224 a
  minute. The loop itself is not slower on `41b9dda`: a round's median is 158–159 ms on both, as in the 221 run.
  In the 199 run the cloud model asked for `max_clicks: 200`, so the loop stopped after 200 clicks in 54.4 s
  (about 221 a minute while it ran). In the 201 run, reading the picture took twice as long (median 30 ms against
  14 ms) in that run only.
- On Windows, some jiuwen runs ended at 55–57 s because the newest frame was too old (`too_slow`); why is being
  looked into. Two more Windows jiuwen runs reached only 2 a minute because the cloud model gave `watch_and_click`
  a wrong area or window; they are not in the table.
- On macOS, one more classic run reached 91 a minute: the cloud model wrote its own pixel loop inside
  `computer_use`, which clicked with no check per click. #139 stops such loops, so it is not counted.
- Cost is the cloud model only. Prompt caching was off in these runs: the tests set the bridge's provider to
  `custom` (through a local proxy), and cache marks are only added for `openrouter`. With caching, as in normal use,
  the classic loop's cost is about a third of the table's.
- The Windows classic cost is estimated from its request count; its run log was overwritten.

## Local model desktop checks

**What it measures.** [`qa/local-model/`](../qa/local-model/README.md): `window_read.py` (reading a window as a
picture), `locate_bench.py` (the local model pointing at a described target), `click_bench.py` (`watch_and_click`:
control mode and area mode, every case where it must stop, look-alike targets). How to run each, and what each
needs, is in [its README](../qa/local-model/README.md). macOS.

## Live tasks: calculator and form

**What it measures.** [`qa/live/run.py`](../qa/live/README.md): an agent (`default`, the classic agent the baseline was recorded with; or `jiuwen`) does two small real tasks
(Calculator, and a form page served by [`form_page.py`](../qa/live/form_page.py)), 1 cold and 3 warm runs each, and
the result is judged against [`baseline.json`](../qa/live/baseline.json). How to run it, the preconditions and the
baseline are in [its README](../qa/live/README.md). macOS.

## Comparison demo

**What it measures.** [`qa/demo/run_demo.py`](../qa/demo/run_demo.py) runs the same tasks on three set-ups of one
checkout:

| Set-up | What it is |
|---|---|
| `default` | computer-use's own agent: the default until the jiuwen agent became it, now `OPENSKYDIVE_AGENT=classic` (a bridge from before that: no `OPENSKYDIVE_AGENT`). Results before then were taken with it under the same name |
| `jiuwen` | `OPENSKYDIVE_AGENT=jiuwen`, with `run_plan`; the local model off (`OPENSKYDIVE_LOCATE=off`) |
| `jiuwen+local` | the jiuwen agent with the local model: `locate` and `watch_and_click` |

The tasks are synthetic canvas pages with no readable controls (export a report, then download it; draw on a
whiteboard; archive the unread tickets in an inbox; harder versions of each; an export that fails) and two
controls (Calculator, a form). Each page judges itself. The report adds, per set-up: success, time, model calls,
the tools the model called, each run's own report against the page's verdict, and the model that really answered
(the suite stops if another model answers). Before taking the desktop it checks that each set-up offers the
tools it should.

**How to run it.** It calls a cloud model through OpenRouter; the key comes from the environment only.

```sh
python3 qa/demo/selftest_runner.py                     # offline, no desktop, no model
OPENROUTER_API_KEY=... python3 qa/demo/run_demo.py --preset demo --model anthropic/claude-haiku-5.5 \
  --bridge-python bridge/.venv/bin/python
```

`--preset tonight` (four tasks, once each, about 10–15 minutes), `demo` (1 cold + 1 warm, about 20–30 minutes),
`full` (every task, 1 cold + 2 warm, seeds 1, 2, 3, about 1 hour). On Windows and Linux the same script runs, with
the platform pieces in [`demo_platform.py`](../qa/demo/demo_platform.py), and the key can stay on a Mac through
[`key_relay.py`](../qa/demo/key_relay.py): see [On Windows and Linux](../qa/demo/README.md#on-windows-and-linux).

### macOS, `--preset full`

Main `d034ec9`, 2026-12-17 00:55–02:00 UTC. Apple M5, 32 GB, macOS 26.6. Claude Haiku 5.5 through OpenRouter
(`anthropic/claude-haiku-5.5`, every answer from it, served by Anthropic); local model `gui-actor-2b-mlx`. Seeds
1, 2, 3; 81 of 81 runs valid. Medians of the warm runs:

| Task | Success default / jiuwen / jiuwen+local | Time default / jiuwen / jiuwen+local |
|---|---|---|
| export | 100% / 100% / 100% | 45.7 / 31.3 / 31.5 s |
| export-hard (a session pop-up to answer in time) | 33% / 0% / 67% | 23.1 / 17.8 / 18.0 s |
| export-fail | 100% / 100% / 100% | 17.7 / 16.1 / 13.8 s |
| whiteboard | 100% / 100% / 100% | 31.9 / 29.2 / 21.6 s |
| whiteboard-hard | 100% / 100% / 100% | 30.6 / 28.1 / 21.2 s |
| inbox | 67% / 100% / 100% | 88.1 / 93.9 / 87.8 s |
| inbox-hard | 100% / 100% / 100% | 141.8 / 129.2 / 121.7 s |
| calc (control) | 67% / 100% / 100% | 11.4 / 12.7 / 10.4 s |
| form (control) | 100% / 100% / 100% | 15.1 / 15.6 / 11.6 s |

Tools the model called, all runs: `default` `computer_use` 212; `jiuwen` `computer_use` 161, `run_plan` 3;
`jiuwen+local` `computer_use` 162, `run_plan` 5, `locate` 0, `watch_and_click` 0 (both were offered in every
request, with the local model loaded). Each of the 8 runs that failed on the page said in its own report that it
had failed; none reported success on a page that was wrong. Three runs per task and set-up: read the success rates
as a direction, not a measurement.

### Linux, `--preset tonight` (once each, informal)

Linux arm64, Ubuntu 24.04, a 1920×1080 virtual display with openbox, Chrome for Testing 160, driver `8f79c0b`;
the local model on torch (`gui-actor-2b-torch`). Claude Haiku 5.5 through OpenRouter, the key kept on the Mac
through the relay; every answer from `anthropic/claude-haiku-5.5`, served by Anthropic. Seed 12.
2026-12-17 00:12 UTC for main `9647d60` (run with `--no-watch`: `watch_and_click` was not on main yet);
`2fcaf06` is main before the jiuwen agent was merged.

| Task | default `2fcaf06` | default `9647d60` | jiuwen `9647d60` | jiuwen+local `9647d60` |
|---|---|---|---|---|
| export | ok, 24.8 s, 6 calls | ok, 29.1 s, 7 calls | ok, 35.8 s, 9 calls | ok, 30.1 s, 8 calls |
| whiteboard | ok, 33.0 s, 8 calls | ok, 33.6 s, 7 calls | ok, 31.3 s, 8 calls | ok, 30.8 s, 8 calls |
| inbox | ok, 190.9 s, 26 calls | ok, 264.0 s, 32 calls | ok, 89.9 s, 15 calls | ok, 82.0 s, 17 calls |
| calc | ok, 18.9 s | ok, 11.3 s | ok, 10.6 s | failed, 14.0 s: the display stayed at "12×7", the agent reported 84 |

On `9647d60` every model call was `computer_use`: neither jiuwen set-up called `run_plan` or `locate`.

### macOS, `--preset tonight`, before the jiuwen agent (once, informal)

Main `2fcaf06`, classic agent loop, 2026-12-16 22:32–22:37 UTC, the same Mac and model, seed 12: export ok 29.3 s
(5 calls), whiteboard ok 33.9 s (6 calls), inbox ok 164.1 s (27 calls, 16 of 16 archived), calc ok 14.8 s
(4 calls).

### Windows

Not run on a desktop yet. The platform layer and the key relay pass their offline self-tests on Windows
(`selftest_platform.py`, `selftest_runner.py --no-e2e`).
