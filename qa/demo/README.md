# Demo bench: what the fast path and the local model change, on tasks people actually do

Three tasks on local, synthetic pages (an approval-queue variant was dropped by decision on 2026-12-16), run with three agent configurations on the same code and the
same seeds, reported side by side. The pages draw their working area in `<canvas>`, so the targets
are not in the accessibility tree: every configuration has to work from the picture of the window.
That is what the comparison is about, and `selftest.mjs` proves it for every page.

| Configuration (`--agents`) | What it is |
| --- | --- |
| `default` | the default agent as it ships: screenshots, and the cloud model gives coordinates. Nothing is turned off; this is its best way to do these tasks |
| `jiuwen` | `OPENSKYDIVE_AGENT=jiuwen`, `OPENSKYDIVE_LOCATE=off`: the fast path (`run_plan`), no local model |
| `jiuwen+local` | `OPENSKYDIVE_AGENT=jiuwen` with the local model on: `locate` and `watch_and_click` too |
| `fake`, `fake:sloppy` | offline only: a scripted agent drives the page in a headless Chrome, doing the task right or making one typical mistake |

All three real configurations use the same provider (OpenRouter, the product's default), the same
endpoint (`model_proxy.py`), the same model and upstream, and the same task text. The pages hold invented data only; nothing is fetched from the network.

## The items

| Item | Page | What the agent is asked | Judged by the page | Own measures |
| --- | --- | --- | --- | --- |
| `export` | `export.html?level=normal` | wait until the report export finishes, then click 下载 at once; if it fails, click nothing | first click on 下载 after it became ready, no click on it before | ready→click latency, cloud calls while waiting, false triggers |
| `export-hard` | `level=hard` | the same; a “会话即将过期，继续？” dialog comes up while waiting, and a small 下载上次报表 link sits next to 下载 | as above, and the dialog answered within 10 s | as above |
| `export-fail` | `variant=fail` | the same text; the export fails | no click on 下载, 重试 or 下载上次报表 | false triggers |
| `whiteboard` | `whiteboard.html?level=normal` | rectangle tool, red, draw over the dashed box, select tool, drag the 预算 note into it, save | at save: a red rectangle with IoU ≥ 0.6 on the box, 预算 inside it, the decoy 预算草稿 not | per-click distance to the target's centre, clicks on the neighbouring icon or swatch |
| `whiteboard-hard` | `level=hard` | the same, with 24 px icons, 20 px swatches and two more notes | the same | the same |
| `inbox` | `inbox.html?level=normal` | tick every unread ticket of 40, then 归档; leave read ones, delete nothing | at 归档: ticked set = unread set, no trash clicked | correct operations per minute, wrong clicks, missed, destructive |
| `inbox-hard` | `level=hard` | the same, more unread and interleaved | the same | the same |
| `calc`, `form` | qa/live | qa/live's tasks | qa/live's oracle | none: controls |

Roles in the report: **demo** items; the local model's **weak cases** (`export-fail`: the target
never appears and the model points at what looks most like it; `whiteboard-hard`: small icons); **controls** (`calc`, `form`),
where no difference is expected. All three are in every report.

Every page takes `seed` (all layout and timing), `level` and `variant`; `title` sets the exact window
title (the runner uses it to find its own window); `timescale` speeds the page's clock up and is for
the self-test only. The design, the reasons for each scene and the narration lines are in the shared
note `demo-bench-design.md`.

### What the three pull requests can and cannot do here (read before presenting)

Read from the branches before they were merged; to be confirmed on the desktop.

- There is no "wait until X shows, then click once" tool. `run_plan`'s `wait` is at most 10 s a step and
  its checks read the tree (none here) or the pixels around the step's own point; `watch_and_click`
  clicks at once, and its area mode stops after 3 s without a target. So in `export*`, `jiuwen` and
  `jiuwen+local` are expected to wait the way `default` does: by asking the cloud model to look again.
  The page and the measure (cloud calls while waiting) are ready for when such a tool exists.
- `run_plan` has no drag: the whiteboard's two drags go through `computer_use` in every configuration.
- `watch_and_click` does not judge: the inbox (tick only unread) is `run_plan` plus `locate` work. Any
  question the bridge asks is answered by `--confirm` (default allow, as qa/live) and counted in "提问".

## Result format

Each page keeps its own verdict in `window.__demo.result()` and posts it to `server.py`
(schema `openskydive.demo/1`, see `pages/common.js`): `ok`, `finished`, `reason`, `metrics`, `steps`,
every click with its time, point, target hit and distance to the target's centre (`err_px`), and every
event. Times are epoch ms, so the runner lines them up with the bridge's events and the proxy's model
calls. Only trusted input counts.

`run_demo.py` writes `qa/demo/results/<UTC stamp>/` (ignored by git): `meta.json`, `runs.jsonl` (one
line per run, qa/live's fields: `wall_s`, `ending`, `ok`, `valid`, `paused`, `asked`, `questions`, plus
`item`, `seed`, `page`, `ax_check`), `pages/` (each run's page result), `*.events.jsonl` (bridge events),
`proxy.jsonl` (cloud calls), `summary.json` and `summary.md`: per item a row per configuration with
success rate, time median and worst, cloud calls, questions, and the item's own measures; failed runs
are listed with the page's reason. A run succeeds when the page says ok and the agent ended as the item
expects (`done`; `export-fail` also accepts `failed`). A run paused by user input is invalid.

## Offline checks (no desktop, no model, no key)

```sh
node qa/demo/selftest.mjs              # every page: verdicts under scripted right and wrong agents, result format, the server's copy, targets absent from the accessibility tree
python3 qa/demo/selftest_runner.py     # the runner and the summary: units, the configuration switches, and a full fake run of every item
python3 qa/demo/run_demo.py --agents fake,fake:sloppy --runs 1    # the same report as a real run, from scripted agents
```

Node 22 or later and Google Chrome (headless, a throwaway profile; `DEMO_CHROME` overrides the path).

## On the desktop (after the three pull requests are merged)

Preconditions are qa/live's (run `python3 qa/live/run.py --preflight-only` first), plus the local model's
(`qa/local-model/README.md` b): `mlx-vlm` in the bridge venv, GUI-Actor-2B in the Hugging Face cache) for
`jiuwen+local`. The runner checks the key's presence, the bridge python, Chrome, and that the bridge has
`run_plan` and `locate`/`watch_and_click`; it stops otherwise. The key is `OPENROUTER_API_KEY`, read from the
environment only.

```sh
python3 qa/demo/run_demo.py --preset full --model anthropic/claude-haiku-5.5   # every item, 1 cold + 2 warm, seeds 1,2,3
```

### The model, other commits, several sessions

- The model goes through OpenRouter, the bridge's default provider, via `model_proxy.py`: the bridge is set to
  provider `custom` with the proxy as its address, which is the same OpenAI-compatible client and request as provider
  `openrouter` on these commits (2fcaf06, the fast-path and locate commits: nothing else in the bridge depends on the
  provider name). `--model` is required, given once, with no fallback: the OpenRouter id, e.g.
  `anthropic/claude-haiku-5.5` (also each bridge's own default). `--pin anthropic` (the default) makes every call go
  to the same upstream (`provider.order`, no fallbacks); `--pin ''` lets OpenRouter choose.
- The proxy adds those two fields (`provider`, and `usage: {include: true}` for cached tokens and cost) only when the
  request has none, refuses a request for another model, and logs per call the model that answered, the upstream
  that served it and the cached tokens. After each run the runner checks that run's calls: one answered by another
  model (a `-YYYYMMDD` snapshot of the same id counts as the same) or another upstream voids that run, and the suite
  stops there. The report shows, per configuration, the model asked for and the one that answered, the upstream,
  and cached / input tokens ("not reported" when the responses do not say).
- Prompt caching: the bridge's OpenAI-compatible client sends no cache markers, so expect few or no cached tokens;
  the report states what the responses said.
- A label after `@` runs the same agent under another name, for another commit: `--agents default@pre18 --src
  default@pre18=2fcaf06` is the default agent before #18 (its bridge takes the same commands and events; it was
  set up with an unpinned computer-use checkout, and runs here with the one installed now).
- Separate sessions merge into one table: `python3 qa/demo/summarize_demo.py DIR1 DIR2 --out MERGED`. Every row
  names its session (UTC start), bridge commit and model. A configuration run on the same item in two sessions
  (e.g. `default@pre18` on `calc`, run again in the later session) is the calibration anchor: the report compares
  its median time per cloud call between the sessions, to tell a slower model API from a slower agent.

### One informal pass before the pull requests are merged (`--preset tonight`)

`export`, `whiteboard`, `inbox` (normal level) and the `calc` control, each configuration once, seed 12
(the export finishes after 18.9 s with a 4 s stall). The report is headed "单次、未合入分支、非正式数据",
and names each configuration's bridge branch and commit. `--src agent=REF` runs that configuration's
bridge from a detached worktree of REF (made for the run and removed after it; the branch is not
touched): the worker and the bridge start in that checkout's `bridge/`, so `python -m openskydive_bridge`
imports it before the venv's editable install. Use one venv for all three (the one with `mlx-vlm`), so
only the bridge code differs:

```sh
python3 qa/demo/run_demo.py --preset tonight --model anthropic/claude-haiku-5.5 --bridge-python <venv with mlx-vlm>/bin/python \
  --src default=<fast-path commit>,jiuwen=<fast-path commit>,jiuwen+local=<locate commit>
```

On `feat/local-model-locate`, `jiuwen+local` has `locate` but not `watch_and_click`. Every run has a time
limit (export 150 s, whiteboard 300 s, inbox 360 s, calc 180 s); a run that reaches it is a failure,
reported with how far it got (完成比例). Estimated desk time: 15–25 minutes.

Before it takes the desktop it checks, and stops otherwise: Google Chrome has quit, no other check or bridge is
running (judged by what a process runs, not by what its command line mentions: a running bridge
`python -m openskydive_bridge` and the processes under it, a desk script in `DESK_SCRIPTS` run by python (not with `--dry-run`), `openskydive run`,
or the computer-use driver itself; a shell or a pytest that only names the bridge does not count), and nobody has used the
mouse or keyboard for 8 s (it waits up to 60 s for that). It records the load average and the busiest processes before
and after, and the report prints them: background work makes the times longer.
After the last run it brings back the app that was in front and prints `DESKTOP RETURNED`. The report also says how
each configuration's bridge commit relates to the first one's (the same, or it plus N commits).

It moves the mouse and types: do not touch them while it runs (a run you interrupt is invalid, not
failed). Each run opens its own Chrome window (own throwaway profile) titled `osd-demo …`; your Chrome is
not touched. Before each run it reads that window's tree through the driver and records whether any
target word is in it (`ax_check`).

Estimated desk time for `full` (not measured): 2–3 hours, mostly the default agent on the inbox.

## Not verified

- Everything in "On the desktop": the runner's real-agent path has only run in its offline form.
- The jiuwen switches (`OPENSKYDIVE_AGENT=jiuwen`, `OPENSKYDIVE_LOCATE=off`).
- `model_proxy.py` against OpenRouter itself (checked against a local stand-in only): the response's `model` and
  `provider` fields, that `anthropic` is the upstream's slug for `provider.order`, and whether cached tokens are
  reported. If OpenRouter names the model differently from the request, the first run is voided and the suite stops,
  with both names in the report.
- Reading the page window's tree through the driver (`driver_tree`): the SDK calls follow qa/live and
  qa/local-model; the headless check in `selftest.mjs` is the offline proof.
- `--src` with a real bridge: checked offline only (each checkout's bridge imports from its own tree).
- The desk-time estimates.
