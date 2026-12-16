# Local model: desktop checks

Two scripts that check, on a real machine, what the offline tests cannot: the driver's per-window
pictures and the locate model. Each runs in one go, judges
itself and writes one JSON result file (default `qa/local-model/results/<time>_<name>.json`,
ignored by git): what ran (commit and whether the tree was dirty, driver commit, machine), the
measurements, each check with PASS or FAIL, and the verdict.

Every script has `--dry-run`, which uses stand-ins for the driver, the windows and the model and
touches nothing on the desktop: it checks the script, not the product. `--real` is the real run.

Run from the repository root with the bridge's venv:

```bash
bridge/.venv/bin/python qa/local-model/window_read.py --real
```

```bash
bridge/.venv/bin/python qa/local-model/locate_bench.py --real
```

## a) window_read.py: reading a window as a picture (read only, about 2 minutes)

Opens one Chrome window with its own throwaway profile (and briefly a second one that covers it).
It clicks and types nothing. It needs no model. It judges:

| Check | Pass when |
|---|---|
| caption | 10 of 10 reads give a PNG of the size the caption says, `onScreen`, usable coordinates |
| redelivery | two reads with nothing changed both give a picture, and the same pixels |
| covered | with another window on top, the picture is still the page |
| preview | the preview stream gives at least 10 frames per second while the page animates (PR #6 looped at 10 Hz); still-page rate and frame size recorded. Also recorded, not judged (`read_parts`): where one read's time goes, from outside the driver: a `print(1)` call (connection and code runner), a call that only finds the app, the whole read (its excess is the driver's capture, PNG encoding and the picture's transfer, not split further without changing the driver), the picture's size, and this side's base64 and PNG decoding |
| text_check | locate's check of a point gives the word on each of the page's two orange patches (one near the top-left, one in the bottom-right corner, where taking the driver's rulers for window is off the most), each found in the delivered picture by its colour; a point on the ruler comes back as not checked. Picture size, rulers and capture size recorded (on Retina the capture is larger). Needs text recognition: fails on Linux |

## b) locate_bench.py: the local model (no mouse; GPU fully used for a few minutes)

Runs the backend the machine has: MLX on Apple silicon, else PyTorch (`OPENSKYDIVE_LOCATE_BACKEND` picks one). On this Mac that means MLX unless told otherwise.

| Part | What | Pass when |
|---|---|---|
| first call | in two fresh processes in turn: default (load on first call) and `OPENSKYDIVE_LOCATE_PRELOAD=1`, each 5 s after building the backend | recorded, no threshold |
| grid | 300 synthetic 16×16 grid pictures, "click the blue square" | p50 ≤ 716 ms per picture and ≥ 98% inside the lit cell (perf-roadmap-v4 T1) |
| star | 50 rounds of the star on a page in its own Chrome window, read through the driver | the same thresholds, against where the page itself says it drew the star (its place in CSS px and the window's sizes, posted with each round, mapped into the window's picture). A round whose page said nothing, or with no picture, is not judged and counted, and at least 90% of the rounds must be judged. Finding the star's outline colour in the picture is a cross-check only (`colour_check`: found, agrees, missing, elsewhere); for the first three rounds where it is missing or elsewhere, the picture is saved next to the results with the colours seen where the star should be |
| absent | 100 grid pictures with no lit cell: the model still points somewhere, its score must tell | ≥ 95% score below locate's floor (0.1; the probability inside the region pointed at) and ≥ 98% of the grid hits at or above it; every score is kept (`raw_scores`) and the best separating threshold recorded |
| small | 100 pictures of a 1440×900 pt window as delivered on Retina (1944×1215 px) with a 22 px target, located in the whole picture and with a 420×300 px `region` | ≥ 98% hits with the region, judged on 100 pictures or more (fewer: shown as SKIP, too few to judge); whole-picture hits recorded (a known weak spot: a target this small in the whole picture is mostly missed) |

`--no-desktop` skips the star part (no driver, no window).

### What b) needs before it can run: for you to decide

| | |
|---|---|
| Install | `mlx-vlm>=0.3` into the bridge's venv (it brings `mlx`): `uv pip install --python bridge/.venv "mlx-vlm>=0.3"`. The download size depends on what is already in the venv; `uv pip install --dry-run …` first shows what it would add. Nothing else is installed. |
| Download | Nothing on this Mac: GUI-Actor-2B (revision `8f87b366…`, 4.45 GB, checksum in `docs/local-model.md`) is already in `~/.cache/huggingface/hub`. On another Mac: the `hf download` command in `docs/local-model.md`, 4.45 GB. The scripts never download. |
| Where | The weights stay in the Hugging Face cache; on this Mac the file itself is in the cache's shared `blobs/bd/` folder, which the model folder links to. Results go to `qa/local-model/results/`. |
| Memory | About 5–6 GB per process that holds the model (4.45 GB of weights, plus working memory). The first-call part loads it in two child processes one after the other, then the main process loads it: at most one copy at a time. This Mac has 32 GB. |
| GPU | Fully used while the grid and star parts run, about 3–6 minutes; other GPU-heavy work slows both down. |
| Duration | About 5–10 minutes in all: two model loads for the first-call part (tens of seconds each), 300 grid pictures, 50 star rounds. |
| Desktop | The star part opens one Chrome window with its own profile, in front once, and reads it; no clicks. |
| Cleanup | `uv pip uninstall --python bridge/.venv mlx-vlm mlx` (and any packages it added, as the dry run listed). Keep the weights to run again; to free the 4.45 GB, `hf cache delete` (it removes the shared blob too; check that nothing else uses that blob first). Delete `qa/local-model/results/` when done. |

## What comes from PR #6 (`bench/pr6-cherry`)

- The star in `pages/star_page.html`: the star drawing from PR #6's dry run page (`dry_page.html`).
- The grid in b): PR #6's benchmark configuration (16×16, 640 px, "click the blue square") and the
  perf-roadmap thresholds it was measured against.
- A Chrome of its own throwaway profile per run, as PR #6's `bridge_bench.py` did, so your own
  Chrome, profile and windows are not touched. Your Chrome may stay open: the check's window has a
  title unique to the run, found in `computer.list_windows` (only windows with exactly that title are
  printed), and read by the app id the driver gives it, `computer.app(<id>)`, as `qa/live/plan_check.py`'s
  focus case does. If no window or more than one has that title, nothing is done.

Not reused: PR #6's ScreenCaptureKit display stream. The bridge reads pictures per window from the
driver, and a) checks that path instead.

## The checks' Chrome

Each check's Chrome starts with `--lang=en-US --disable-features=Translate` and a profile whose preferences turn
off translation, the default-browser check and password saving: a "Translate this page?" bubble once sat over the
page's top-right corner in the window's picture.
