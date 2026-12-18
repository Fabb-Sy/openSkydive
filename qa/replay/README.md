# Replay bench and clock rows

Two tools that need no desktop, no driver, no cloud model and no key.

## Replay bench: `bench.py`

One command plays watch_and_click's area loop on replayed screens, on the real clock, with the bridge's own
`WatchAndClick(region=...)`, `Authorizer` and `Arbiter`. The screens are the bridge tests' game board
(`bridge/tests/area_scenes.py`), rendered as the driver delivers them; a hit lights another cell. A stand-in driver
takes the clicks. The model is a stand-in that finds the lit cell by its colour (`--think-ms` adds a fixed delay per
look), or the local model the app would load (`--locator app`, which needs its weights: [docs/local-model.md](../../docs/local-model.md)).

```sh
bridge/.venv/bin/python qa/replay/bench.py                                  # 20 s, stand-in model
bridge/.venv/bin/python qa/replay/bench.py --seconds 10 --speech-at 6       # a voice 6 s in
bridge/.venv/bin/python qa/replay/bench.py --audio voice.wav --audio-at 5   # a recorded voice (16-bit WAV)
```

**The voice.** When speech starts, the bench sends the arbiter a pause, as the planned voice detector will. That
detector is not built. With `--audio`, speech is found by loudness alone: three 20 ms blocks above `--threshold-db`.
This is a stand-in, and its own delay (60 ms) is in the numbers. With `--speech-at`, the pause goes at the moment
given. Either way, the bench measures what happens after the pause is sent: how many clicks still go out, when the
last one does, and when the loop ends.

**What it writes** (in `--out`, default `qa/replay/results/<time>/`, ignored by git):

* `run.jsonl`: the run log, in the app's format (`bridge/openskydive_bridge/run_log.py`): timings only, no window
  text;
* `result.json`: clicks a minute, hits and wrong clicks, reaction to a new target (p50/p95), each cycle stage's
  median, how the loop ended, and the voice numbers, bound to the commit (and whether the tree was dirty), the
  machine, the model and the arguments;
* `clock.svg`: the clock row.

It also prints the clock row as text.

**What it does not measure.** The driver's click, the screen stream and the desktop's own delays (see the
[blue-square click benchmark](../live/click_bench/README.md) for those), and any cloud model.

## Clock rows: `clock_rows.py`

Puts one run's moments on one time line. Lanes are voice, control (pause, resume, stop, steer), model calls, tool
calls, the area loop's look / think / act, clicks, and screen changes. Works on any run log: the bench's, or one the
app wrote (by default `runs/` beside the bridge's MCP file; see `run_log.py`).

```sh
bridge/.venv/bin/python qa/replay/clock_rows.py <run.jsonl> --svg clock.svg
```

```
        0 ms                                       4800 ms
voice                                           ██████████
control                                         |
look    █████████████████████████████████████████
think   ██████████████████ ██████████████████████
act     █████████████████████████████████████████
clicks  ||||||||||||||||||| |||||||||||||||||||||
        one character = 98 ms
```

The offline tests are `bridge/tests/test_replay_bench.py`.
