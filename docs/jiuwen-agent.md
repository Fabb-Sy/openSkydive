[← openSkydive](../README.md)

# The jiuwen agent (the default)

Tasks run with an agent assembled on openJiuwen's `DeepAgent`. It became the default in place of the agent
computer-use ships, which is still there as the classic agent. Unset, or set to `jiuwen` or `default`,
`OPENSKYDIVE_AGENT` runs the jiuwen agent. Any other value than `classic` runs no agent: each task fails at once, and
the app shows why, naming the variable and its values, so a misspelling never runs an agent you did not pick.

It uses the same model settings, keys, modes, Private mode and checks as the classic agent, and has two tools:

- `computer_use`, the classic agent's tool, unchanged;
- `run_plan`, which carries out several steps in one app in one model call: clicks, typing, keys,
  scrolls and waits, each by an element of the app's tree. Each step can carry a check, such as a text that
  must be in the tree afterwards. The plan stops at the first check that fails, at a dialog or sheet that
  opens, or when you pause, stop or change the instruction. A step the plan counts as risky (one the gate
  would ask about, a shortcut not known to be harmless, keys it cannot read, typing into whatever has the focus)
  is asked about first. In a dry run and in Guide mode each step is shown in turn and none runs.

These tools are only on the jiuwen agent; the classic agent does not have `run_plan`.

A new instruction while a task runs (a follow-up typed or said in the bar) is read at the agent's next model call,
in the same run: the step in progress ends first (at most 15 s for a step that sends input), the steps the model
had planned after it do not run, and a plan stops at its next step. The classic agent stops the task and starts
it again with the new instruction instead.

## The classic agent

`OPENSKYDIVE_AGENT=classic` runs the agent that was the default before: computer-use's `ComputerUseAgent`, with
`computer_use` alone, the same checks, and a task stopped and started again for a new instruction. The bridge reads
the variable when it starts. An app opened from the Dock, the Start menu or a launcher does not see a variable set
in a shell profile:

- macOS: `launchctl setenv OPENSKYDIVE_AGENT classic`, then quit and open openSkydive
  (`launchctl unsetenv OPENSKYDIVE_AGENT` to go back; it lasts until you log out);
- Windows: Settings → System → About → Advanced system settings → Environment Variables, a user variable
  `OPENSKYDIVE_AGENT` with the value `classic`, then quit and open openSkydive;
- Linux: a line `OPENSKYDIVE_AGENT=classic` in a file in `~/.config/environment.d/`, then log out and in;
- from a checkout: `OPENSKYDIVE_AGENT=classic scripts/start.sh`.

Differences you may notice: the classic agent trims earlier screenshots and text before every model call; the
jiuwen agent does it once, before the first model call of each instruction, so its prompt cache holds better and its
conversation grows faster within one instruction: on the qa/demo tasks (139 runs, Haiku 5.5) by about 2,400 tokens
a model call (median; at most 5,400), against 1,500 for the classic agent. One instruction makes at most 40 model
calls, so it ends at about 110,000 to 230,000 tokens: inside the 1,000,000-token window of Haiku 5.5 and Sonnet 5.5,
but a model with a window of 128,000 tokens or so can reach it. The jiuwen agent does not summarise the
conversation: the task then fails, and the app says that the conversation grew longer than the model can read and
to start a new task or choose a model with a larger window. The classic agent carries openJiuwen's summariser, which is
built to summarise once when the provider refuses the conversation as too long and then try again; that path was
not measured here. The classic agent keeps no run
log.

What it sends to the model provider is what the classic agent sends: your task, and the screenshots and
accessibility text of the app it works in. `run_plan`'s answer to the model holds the app's accessibility
text after the plan and, when a check fails, up to three short lines of what the app shows instead, with
keys held in the bridge's environment replaced.

It keeps a run log on this computer, one JSONL file per run, the latest 20, in `runs` beside the file the app
writes for the bridge (or in the folder `OPENSKYDIVE_RUN_LOGS` names; `off` turns it off). It holds timings
and step kinds, not your task, window titles, trees or code; typed text only by its length.

Both agents list the running apps once before a task's first step, and again when an app quit or restarted
since it was last read, so a read finds the app's new process. The list is not sent to the model.

## The local model: `locate` (off by default)

The jiuwen agent can also find a described target ("the third star") in an app's window with a vision model
that runs on this computer, GUI-Actor-2B, and click it there. It is off by default: openSkydive does not ship
the model or its runtime, and the bridge never downloads anything. It turns on when all three are there:

1. **The jiuwen agent**: the default (not `OPENSKYDIVE_AGENT=classic`).
2. **A backend** in the bridge's environment, after `scripts/start.sh` has set it up once. On Apple silicon:

   ```bash
   uv pip install --python bridge/.venv -e "bridge[local-mlx]"
   ```

   On Linux or Windows with an NVIDIA card it is PyTorch instead (`bridge[local-torch]`, after the CUDA build of
   `torch` and `torchvision`): see [docs/local-model.md](local-model.md#1-install-a-backend-into-the-bridges-environment-in-a-checkout).
   For the installed Windows or Linux app, PyTorch goes into the app's own runtime instead: see
   [With the installed app](local-model.md#with-the-installed-app).
   About 780 MB.
3. **The model's files**, about 4.5 GB, at the pinned revision, into the Hugging Face cache
   (`~/.cache/huggingface/hub`):

   ```bash
   bridge/.venv/bin/hf download microsoft/GUI-Actor-2B-Qwen2-VL "model.safetensors" "config.json" "generation_config.json" "preprocessor_config.json" "chat_template.json" "tokenizer.json" "tokenizer_config.json" "vocab.json" "merges.txt" "added_tokens.json" "special_tokens_map.json" --revision 8f87b366d004425a9823502553e2097c71116ece
   ```

   The bridge checks each file's SHA-256 before it loads the model; to check the large one by hand, see
   [docs/local-model.md](local-model.md#3-what-the-bridge-checks).

It needs about 5 GB of memory while loaded (Apple silicon, or an NVIDIA card; a CPU only when you ask for it).
A call takes about 1 s. To see whether it is on, and why not:

```bash
cd bridge && .venv/bin/python -c "import os; from openskydive_bridge.locate_model import choose, Unavailable; b = choose(os.environ); print('locate is not offered: ' + b.reason if isinstance(b, Unavailable) else 'locate is offered')"
```

The bridge's log says the same line when the agent starts. `OPENSKYDIVE_LOCATE=off` turns it off again;
`OPENSKYDIVE_LOCATE_PRELOAD=1` loads the model when the agent starts instead of at the first call. Settings,
what `locate` answers and its known limits: [docs/local-model.md](local-model.md). Licences: the model's
weights are MIT, built on Qwen2-VL-2B-Instruct (Apache 2.0); the code adapted from GUI-Actor is MIT (see
[Acknowledgements](../README.md#acknowledgements)).

## Repeated clicking: `watch_and_click` (off by default)

With `locate` on, the jiuwen agent can also click the same kind of target again and again with the real
mouse, using the same model and files (nothing more to download). There is no switch of its own: it is
offered with `locate` on macOS and Windows (the driver's text recognition), where the desktop's idle time
can be read, and not with `OPENSKYDIVE_LOCATE_DEVICE=cpu`. `OPENSKYDIVE_LOCATE=off` turns it off too. Not on
Linux. The bridge's log says when it is not offered, and why.

- **Control mode**: one control in one place (a counter's button, a Next button that stays put). Before each
  click it checks that the control is still the same: place, text, the text beside it, the window's text,
  its look. It stops when any of them changes.
- **Area mode** (`region`): a target with no text that shows somewhere new each time (a game's lit cell),
  inside an area of the window you agree to. Also needs the app in front and the pointer to be readable,
  and this app's overlay to show the question's picture.

It asks you every time it starts, even with confirmations off (the area mode with a picture of the area).
Default limits 30 s and 600 clicks, at most 120 s and 1000.

**To stop it**: in the area mode, press **Esc** once or move the mouse (the pill says so; while it clicks,
the bar lets clicks through and cannot be clicked). In the control mode, Esc Esc, Stop, or using the mouse or
keyboard. Both stop when another app comes to the front, at their limits, and with a pause, a stop or a new
instruction.

**Guaranteed**, whatever the model answers, because the bridge checks each click itself: every click lands
inside the control or the area you agreed to, in that window; it is asked every time it starts; in the area
mode nothing is clicked until the overlay has said it stepped aside and holds Esc, and at most one click is
sent after your input begins (with the exceptions in the docs). **Best effort**: whether what it clicks is
the thing you mean. Details, the known limits (among them: the pointer tolerance is not yet measured on the
desktop, and nothing is verified on a real Windows machine yet):
[docs/local-model.md](local-model.md#watch_and_click-repeated-clicking-off-by-default).
