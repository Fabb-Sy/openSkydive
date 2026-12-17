<p align="center">
  <img src="brand/banner.svg" width="840" alt="openSkydive. Command your desktop as fast as you can say it. Any model. 10x faster than traditional computer-use agents.">
</p>

<p align="center">
  An open-source alternative to OpenAI Skydive, for macOS, Windows and Linux (X11).
</p>

<p align="center">
  <a href="https://github.com/ThinkFlowLab/openSkydive/actions/workflows/build.yml"><img src="https://github.com/ThinkFlowLab/openSkydive/actions/workflows/build.yml/badge.svg" alt="Build installers"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="License: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 or later">
  <img src="https://img.shields.io/badge/Windows-supported-0078D4?logo=windows" alt="Windows">
  <img src="https://img.shields.io/badge/Linux-X11-FCC624?logo=linux&logoColor=black" alt="Linux, X11 sessions">
  <img src="https://img.shields.io/badge/status-alpha%200.1.0-orange" alt="Status: alpha, version 0.1.0">
  <img src="https://img.shields.io/badge/MCP-server-6E56CF" alt="MCP server">
</p>

<p align="center">
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-macOS.dmg"><img src="brand/download-macos.svg" width="260" alt="Download openSkydive for macOS 14 or later on Apple silicon (DMG)"></a>
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-Windows-setup.exe"><img src="brand/download-windows.svg" width="260" alt="Download openSkydive for Windows x64 (setup .exe)"></a>
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-Linux.deb"><img src="brand/download-linux.svg" width="260" alt="Download openSkydive for Linux x64 (.deb)"></a>
</p>

<p align="center"><sub>To build from source, see the quick start below.
The Linux .deb needs a system whose python3 is 3.12, such as Ubuntu 24.04.</sub></p>

openSkydive is a small glass overlay at the top of your screen. Press **⌥Space** (Windows and Linux: **Ctrl+Shift+Space**),
say or type a task, and an agent clicks and types through your apps to do it. The pill shows each step as it
happens. **Esc Esc** stops it at any time.

The agent is [openJiuwen computer-use](https://github.com/openJiuwen-ai/computer-use). It reads each app's
accessibility tree and screenshots, then clicks and types through its own native drivers. You pick the model.
Its harness is described in [Towards Hyper Agents for Long-Horizon Computer Use](https://arxiv.org/abs/2611.36988)
(Yu et al., 2026).

## What it can do

Each clip is a short slice of a long workflow from [OSWorld 2.0](https://osworld-v2.xlang.ai/), a benchmark of
computer-use tasks. These are scripted demos. The steps play from a script in `scripts/demo-grid/`. The pill is drawn
larger than in the app so it stays readable. Recordings of the real agent will replace them.

<table>
  <tr>
    <th width="50%">File an expense claim from a receipt</th>
    <th width="50%">Keep a purchase sheet in sync with chat</th>
  </tr>
  <tr>
    <td><img src="assets/demo/expense-claim.gif" width="100%" alt="The agent finds an order email in Thunderbird, fills in an ExpenseFlow claim form, and asks before it submits the claim."></td>
    <td><img src="assets/demo/purchase-sheet.gif" width="100%" alt="The agent copies approved purchase requests from a team chat into LibreOffice Calc and adds an approval that arrives while it works."></td>
  </tr>
  <tr>
    <td>Finds the order in Thunderbird and fills in the claim form. It asks before it submits.<br><sub>Adapted from the OSWorld 2.0 ExpenseFlow workflow</sub></td>
    <td>Sarah approves two monitors while the agent works. The agent adds her row before it finishes.<br><sub>Adapted from OSWorld 2.0 Task035</sub></td>
  </tr>
  <tr>
    <th>Model a bracket from a drawing</th>
    <th>Ask when two sources disagree</th>
  </tr>
  <tr>
    <td><img src="assets/demo/cad-bracket.gif" width="100%" alt="The agent reads a bracket drawing, builds the part in FreeCAD feature by feature, and exports a STEP file."></td>
    <td><img src="assets/demo/ask-first.gif" width="100%" alt="The agent finds different totals on an invoice and a quote, turns the screen edge amber, and asks before it uses the invoice total."></td>
  </tr>
  <tr>
    <td>Reads the dimensions off the drawing, builds the part in FreeCAD and exports a STEP file.<br><sub>Adapted from the OSWorld 2.0 FreeCAD bracket task</sub></td>
    <td>The invoice and the quote give different totals. The screen edge turns amber and the agent waits for your answer.<br><sub>Inspired by the OSWorld 2.0 proactive-interaction category</sub></td>
  </tr>
</table>

To record the clips again, run `uv run scripts/demo-grid/record.py` (it needs Chrome and ffmpeg).

## Quick start

### macOS

```bash
git clone https://github.com/ThinkFlowLab/openSkydive && cd openSkydive
scripts/start.sh
```

The first run sets everything up (a few minutes, once). Then a window asks for the two things the agent needs,
and skips any you already have:

1. **Permissions.** Accessibility and Screen Recording. The window opens System Settings at the right place;
   turn on **Jiuwen CUA**, the helper openSkydive sees and clicks through. The window moves on by itself once
   each permission is on.
2. **A model key.** The default model, `openrouter/anthropic/claude-haiku-5.5`, needs an OpenRouter key.
   Paste it there (it goes to the system keychain), or export `OPENROUTER_API_KEY` in your shell profile.

Open that window again any time from the menu bar: **Permissions and key…**

You need [uv](https://docs.astral.sh/uv/), [Rust](https://rustup.rs), [Node.js](https://nodejs.org) and the
Command Line Tools (`xcode-select --install`). `start.sh` says which one is missing.

Without a key, `scripts/start.sh --demo` plays a scripted agent. It needs no key and clicks nothing.

### Windows

You need Windows x64 with .NET Framework 4.8 (the agent's Windows driver is compiled with its C# compiler),
[uv](https://docs.astral.sh/uv/), [Rust](https://rustup.rs), [Node.js](https://nodejs.org), Git and the Visual
Studio C++ Build Tools. In PowerShell:

```powershell
git clone https://github.com/ThinkFlowLab/openSkydive; cd openSkydive
Set-ExecutionPolicy -Scope Process Bypass -Force
scripts\build-exe.ps1 -Install
```

`build-exe.ps1 -Install` builds the agent and the setup `.exe`, then installs it for the current user.
`Set-ExecutionPolicy -Scope Process Bypass -Force` lets this PowerShell window run the script. SmartScreen warns
on first run because the installer is unsigned. Choose More info → Run anyway.

### Linux

openSkydive needs an X11 session. On Wayland the agent can read apps, but it can't take screenshots, click or
type. `start.sh` warns when the session is Wayland. Pick an X11 session, such as "GNOME on Xorg" or
"Plasma (X11)", at the login screen.

You need [uv](https://docs.astral.sh/uv/), [Rust](https://rustup.rs), [Node.js](https://nodejs.org), Git and the
packages in `scripts/linux-packages.txt`. On Debian or Ubuntu:

```bash
git clone https://github.com/ThinkFlowLab/openSkydive && cd openSkydive
sudo apt install $(cat scripts/linux-packages.txt)
scripts/start.sh
```

The window that opens asks only for a model key. Linux has no permissions for it to request. The key goes to
the Secret Service keyring (GNOME Keyring or KWallet). The agent reads apps through AT-SPI, the Linux
accessibility bus. That part runs on the system Python, `/usr/bin/python3`. Set `COMPUTER_USE_PYTHON` to use
another one. The agent's authors test on Debian 13 and report that listing apps can time out on Debian 12.

What differs on Linux:

- The overlay can appear in the agent's screenshots. Tauri can't hide a window from screen capture on Linux.
- Voice works only where WebKitGTK, the Linux webview, has speech recognition. Without it, type the task.
- The menu bar popover opens at the top of the screen, where the pill is. openSkydive can't tell where the tray
  icon is, because Tauri reports no tray icon clicks on Linux. The tray menu works.
- Guide mode places its rings on the whole X screen. With several monitors or display scaling, a ring can land
  off its target.

## Check your setup

`--doctor` prints one line per thing the agent needs, marked `ok`, `missing` or `warn`, then a numbered list
of fixes. It checks the macOS permissions for the agent's helper (Accessibility and Screen Recording), the
Linux desktop session (X11 or Wayland), the model chosen in Settings → Models, whether that model's key is in
the keychain or the environment, and whether the agent runtime loads. It prints the names of keys and where it
found them, never the keys. It exits with 0 when the agent has everything it needs, and with 1 otherwise.

Add `--ping` to send the chosen model one short request as well. The request uses a few tokens on your model
account, so the check sends it only when asked.

| Installed from | Command |
| --- | --- |
| macOS disk image | `/Applications/openSkydive.app/Contents/MacOS/openskydive --doctor` |
| Windows setup `.exe` | `& "$env:LOCALAPPDATA\openSkydive\openskydive.exe" --doctor \| Out-Host` in PowerShell |
| Linux `.deb` | `/usr/bin/openskydive --doctor` |
| A checkout (`scripts/start.sh`) | `cargo run --manifest-path src-tauri/Cargo.toml --quiet -- --doctor` |

On Windows the app has no console window of its own. The `| Out-Host` pipe makes PowerShell wait for the
check and print what it says.

## Features

- **Voice or text.** Speak while the bar is open, or type. A finished sentence starts the task.
- **Three modes.** Act does the task. Dry run shows each step and clicks nothing. Guide shows you each step to
  do yourself.
- **Asks before risky steps.** Before sending, deleting or paying, the agent asks and waits for you. See
  [How sure is "asks first"?](#how-sure-is-asks-first)
- **Stop and pause.** Esc Esc stops the task. Touching the mouse or keyboard just before the agent acts pauses
  it.
- **Any model.** OpenRouter, Anthropic, OpenAI, Google, Ollama, LM Studio, or any OpenAI-compatible server.
- **MCP server.** Claude Code, Codex, Cursor and other MCP clients can start tasks that show in the overlay.
- **Three looks.** A pill at the top of the screen, a menu bar popover, or Beebou the mascot in a corner.
- **Local history.** Finished tasks are listed on your computer, with no screenshots.
- **Private mode.** The agent sees and acts in one app you pick. See [Private mode](#private-mode).

## Coming soon

- **Duplex voice.** The agent listens while it speaks and works. You can interrupt it mid-task by talking.
- **vLLM-Omni support.** Serve omni-modal models (speech, images and text in one model) with
  [vLLM-Omni](https://github.com/vllm-project/vllm-omni) and point openSkydive at them.
- **Local inference.** A model that runs inside openSkydive, with no key, no network and no separate server.

## How it works

```mermaid
flowchart TB
    U(["You: voice or text"])
    C(["Other agents via MCP"])

    subgraph app ["openSkydive"]
        O["<b>Overlay</b><br/>TypeScript"]
        R["<b>Rust core</b><br/>Tauri 2"]
        B["<b>Python bridge</b>"]
        A["<b>openJiuwen</b><br/>computer-use agent"]
    end

    M[("Model provider")]
    P[["Your apps"]]

    U --> O
    C -->|"127.0.0.1 socket"| R
    O <-->|"commands and events"| R
    R <-->|"one JSON line each way"| B
    B --> A
    A <--> M
    A -->|"clicks and keystrokes"| P
    P -.->|"accessibility tree,<br/>screenshots"| A

    classDef person fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
    classDef core fill:#ede9fe,stroke:#7c3aed,stroke-width:2px,color:#3b0764
    classDef agent fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#14532d
    classDef outside fill:#f3f4f6,stroke:#6b7280,stroke-width:2px,color:#111827
    class U,C person
    class O,R,B core
    class A agent
    class M,P outside
    style app fill:transparent,stroke:#a78bfa,stroke-width:2px,stroke-dasharray:6 4
```

The overlay sends commands (`start`, `stop`, `pause`, `answer`) and draws the events that come back (`step`,
`confirm`, `done`, `failed`). The Rust core starts the bridge, registers the global hotkeys and reads keys from
the keychain. The TypeScript, Rust and Python tests all check the same contract, `protocol/fixtures.jsonl`.

## Modes

| Mode | What happens |
| --- | --- |
| Act | The agent does the task. It tries to ask first before sending, deleting or paying. |
| Dry run | The agent plans and shows each step; nothing is clicked or typed. |
| Guide | The agent shows you each step to do yourself. |

The screen's edge glows blue while the agent works, and amber when it needs you.

If you touch the mouse or keyboard just before the agent clicks or types, it pauses. The bar says so, and
**Resume** (or ⌘P in the panel) continues. What you pressed to start the task or to resume doesn't count, and neither do
the agent's own clicks. Turn it off in Settings → Privacy and safety.

### Notes for one app

Keep short notes the agent follows in one app, for example Mail: *Sign emails with 'Best, Sam'*. Add and remove
them in Settings → Notes for one app. A task gets an app's notes when its request names the app, or when that app
was in front as you last opened the bar (on macOS). Other tasks never see them. You can keep notes for 10 apps, 5 notes per
app, 200 characters per note. The check before risky steps never reads notes, and the agent is told that
notes change no confirmation. *Never send notes* keeps them stored and sends none.

### How sure is "asks first"?

openSkydive judges whether a step is risky only from the words the agent uses to describe it. This catches most
risky steps and misses some. For a hard guarantee, turn on Settings → Privacy and safety → *Ask before every
click or keystroke*. With it on, every step that changes anything waits for you.

## Private mode

Turn on Settings → Privacy and safety → *Private mode*, then pick the app to share from the list of running
apps. The agent then works in that app only. The task is not written to History. While a task runs, the
pill and the panel show the app, for example "Sharing: Mail". With Private mode on and no app picked, a task
does not start. The bar says to pick an app, and Settings opens at Privacy and safety. A task from another agent
through MCP is turned down with the same reason.

Before each step runs, openSkydive checks the step's Python code. The check passes a step only if every use of
the desktop is `computer.app("Mail")`, with the name of the app you picked. It refuses:

- screenshots and reads of the whole screen,
- other apps, an app chosen by number or window title, and the app list,
- clicks and keys sent to the whole screen instead of to the app,
- imports, class statements, class patterns in `match`, and `str.format`,
- builtins outside a short list of plain ones such as `len` and `print`, for example `type`, `getattr`,
  `eval` and `exec`,
- names that start with an underscore, and generator, coroutine, frame and traceback attributes such as
  `gi_frame` and `f_globals`.

A refused step does not run and is not shown. The model is told which app it may use. In Dry run and Guide,
steps that click or type never run, and they are shown as before. Steps from another agent through MCP get the same check.

Windows on top of the shared app stay out of its screenshots. openJiuwen captures one window's own pixels:
ScreenCaptureKit on macOS, Windows.Graphics.Capture or PrintWindow on Windows, XComposite on X11. This is from
reading openJiuwen's source. It was not tested on each system.

What Private mode does not guarantee:

- **Code written to get past the check could still reach another app.** The check reads the code text before
  it runs. The code then runs as Python with openSkydive's rights, and openJiuwen has no setting that limits it
  to one app. The check refuses only the routes listed above. Python may have other routes that the check
  misses.
- **Saved methods for the shared app run code the check does not read.** openJiuwen can add methods saved
  for an app, for example by an earlier task, to `computer.app("Mail")`. From reading openJiuwen's source,
  those methods act on the shared app, but their code is not checked.
- **What the shared app shows goes to the model**, including anything from another app that it displays, such
  as a pasted screenshot or a quoted message.
- **Guide mode can place a circle off its target**, because Guide circles use whole-screen coordinates and
  Private mode refuses whole-screen screenshots.

## Shortcuts

| Action | macOS | Windows and Linux | Works |
| --- | --- | --- | --- |
| Open the panel / back to the pill | ⌥Space | Ctrl+Shift+Space | anywhere |
| Stop | Esc Esc | Esc Esc | anywhere, while a task runs |
| Pause / resume | ⌘P | Ctrl+P | in the panel |
| Microphone | ⌘D | Ctrl+D | in the panel |
| Act / Dry run / Guide | ⌘1 / ⌘2 / ⌘3 | Ctrl+1 / 2 / 3 | in the panel |
| Allow / skip a confirmation | ⌘↩ / ⌘⌫ | Ctrl+Enter / Ctrl+Backspace | in the panel |
| Run again | ⌘R | Ctrl+R | in the panel |
| History / Settings | ⌘Y / ⌘, | Ctrl+H / Ctrl+, | in the panel |

Each button in the overlay shows its shortcut. The pill shows only ⌥Space and Esc Esc, because the other keys
work only while the panel has the keyboard.

Change any of them in Settings → Shortcuts: click a shortcut and press the new keys. Esc Esc is fixed. Settings →
Shortcuts → *Show shortcuts on buttons* hides the key caps.

## Models

Pick a provider and a model in Settings → Models, or set `OPENSKYDIVE_PROVIDER` and `OPENSKYDIVE_MODEL`. openSkydive reaches every
provider through its OpenAI-compatible endpoint.

| Provider | Key |
| --- | --- |
| OpenRouter (default) | `OPENROUTER_API_KEY` |
| Anthropic | `ANTHROPIC_API_KEY` |
| OpenAI | `OPENAI_API_KEY` |
| Google | `GEMINI_API_KEY` |
| Ollama, on this computer | none |
| LM Studio, on this computer | none |
| Custom OpenAI-compatible URL | `OPENSKYDIVE_API_BASE`, and `OPENSKYDIVE_API_KEY` if it needs one |

Error text in the overlay, in History and in the bridge's log shows `[redacted]` in place of a key. The bridge
replaces the value of each variable above (8 characters or longer), and anything shaped like a key: a value of 16
or more characters, with a digit, after `Bearer`, after `sk-`, or after a name such as `key`, `apikey`, `api_key`,
`x-api-key` or `access_token` followed by `=` or `:`. It also replaces the password in a
`user:password@` URL. openJiuwen writes no log files of its own; its log lines go to the bridge's log.

### The jiuwen agent (opt-in)

Set `OPENSKYDIVE_AGENT=jiuwen` to run tasks with an agent assembled on openJiuwen's `DeepAgent` instead of
the default one. Unset, or set to `default`, the default agent runs as before. Any other value stops the
bridge with an error that names the variable, so a misspelling never runs an agent you did not pick.

It uses the same model settings, keys, modes, Private mode and checks as the default agent, and has two tools:

- `computer_use`, the default agent's tool, unchanged;
- `run_plan`, which carries out several steps in one app in one model call: clicks, typing, keys,
  scrolls and waits, each by an element of the app's tree. Each step can carry a check, such as a text that
  must be in the tree afterwards. The plan stops at the first check that fails, at a dialog or sheet that
  opens, or when you pause, stop or change the instruction. A step the plan counts as risky (one the gate
  would ask about, a shortcut not known to be harmless, keys it cannot read, typing into whatever has the focus)
  is asked about first. In a dry run and in Guide mode each step is shown in turn and none runs.

These tools are only on the jiuwen agent; the default agent does not have `run_plan`. Making the jiuwen
agent the default is a separate step, for later.

What it sends to the model provider is what the default agent sends: your task, and the screenshots and
accessibility text of the app it works in. `run_plan`'s answer to the model holds the app's accessibility
text after the plan and, when a check fails, up to three short lines of what the app shows instead, with
keys held in the bridge's environment replaced.

It keeps a run log on this computer, one JSONL file per run, the latest 20, in `runs` beside the file the app
writes for the bridge (or in the folder `OPENSKYDIVE_RUN_LOGS` names; `off` turns it off). It holds timings
and step kinds, not your task, window titles, trees or code; typed text only by its length.

Both agents list the running apps once before a task's first step, and again when an app quit or restarted
since it was last read, so a read finds the app's new process. The list is not sent to the model.

#### The local model: `locate` (off by default)

The jiuwen agent can also find a described target ("the third star") in an app's window with a vision model
that runs on this computer, GUI-Actor-2B, and click it there. It is off by default: openSkydive does not ship
the model or its runtime, and the bridge never downloads anything. It turns on when all three are there:

1. **The jiuwen agent**: `OPENSKYDIVE_AGENT=jiuwen` (above).
2. **A backend** in the bridge's environment, after `scripts/start.sh` has set it up once. On Apple silicon:

   ```bash
   uv pip install --python bridge/.venv -e "bridge[local-mlx]"
   ```

   On Linux or Windows with an NVIDIA card it is PyTorch instead (`bridge[local-torch]`, after the CUDA build of
   `torch` and `torchvision`): see [docs/local-model.md](docs/local-model.md#1-install-a-backend-into-the-bridges-environment).
   About 780 MB.
3. **The model's files**, about 4.5 GB, at the pinned revision, into the Hugging Face cache
   (`~/.cache/huggingface/hub`):

   ```bash
   bridge/.venv/bin/hf download microsoft/GUI-Actor-2B-Qwen2-VL "model.safetensors" "config.json" "generation_config.json" "preprocessor_config.json" "chat_template.json" "tokenizer.json" "tokenizer_config.json" "vocab.json" "merges.txt" "added_tokens.json" "special_tokens_map.json" --revision 8f87b366d004425a9823502553e2097c71116ece
   ```

   The bridge checks each file's SHA-256 before it loads the model; to check the large one by hand, see
   [docs/local-model.md](docs/local-model.md#3-what-the-bridge-checks).

It needs about 5 GB of memory while loaded (Apple silicon, or an NVIDIA card; a CPU only when you ask for it).
A call takes about 1 s. To see whether it is on, and why not:

```bash
cd bridge && .venv/bin/python -c "import os; from openskydive_bridge.locate_model import choose, Unavailable; b = choose(os.environ); print('locate is not offered: ' + b.reason if isinstance(b, Unavailable) else 'locate is offered')"
```

The bridge's log says the same line when the agent starts. `OPENSKYDIVE_LOCATE=off` turns it off again;
`OPENSKYDIVE_LOCATE_PRELOAD=1` loads the model when the agent starts instead of at the first call. Settings,
what `locate` answers and its known limits: [docs/local-model.md](docs/local-model.md). Licences: the model's
weights are MIT, built on Qwen2-VL-2B-Instruct (Apache 2.0); the code adapted from GUI-Actor is MIT (see
Acknowledgements).

#### Repeated clicking: `watch_and_click` (off by default)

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
Default limits 30 s and 200 clicks, at most 120 s and 1000.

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
[docs/local-model.md](docs/local-model.md#watch_and_click-repeated-clicking-off-by-default).

## Appearance

Settings → Appearance: **Top pill** (default), **Menu bar popover** (opens under the tray icon), or **Mascot**
(Beebou sits in a corner and shows the work; the bar appears only when it needs you).

While a task runs you see it one of two ways, in whichever of those places:

- **Pill** (default): one steady line with the current step. It never changes width or jumps.
- **Panel**: the whole task. Every step with a tick, the full answer, earlier turns, and a box to follow up.

<table>
  <tr>
    <th width="50%">Pill</th>
    <th width="50%">Panel</th>
  </tr>
  <tr>
    <td valign="top"><img src="assets/appearance/pill.png" width="100%" alt="The pill during a task: the current step, Choosing PDF, with the step count, time, an expand button, Pause and Stop."></td>
    <td valign="top"><img src="assets/appearance/panel.png" width="100%" alt="The panel after the task: four ticked steps, the answer Saved Q3-revenue.pdf to Desktop, and a box to follow up."></td>
  </tr>
</table>

Press **⌥Space** to open the panel and type there, and again to go back to the pill. To start in the panel
instead, choose it under "Open tasks as".

## Use it from other agents (MCP)

```mermaid
flowchart TB
  caller(["Claude Code or Codex"]) -->|"MCP over stdio"| mcp["<b>openSkydive --mcp</b>"]
  mcp -->|"socket on 127.0.0.1, with token"| app["<b>openSkydive app</b><br/>overlay, Allow or Skip"]
  app -->|"Drive: the caller's act code"| apps[["Your apps"]]
  app -->|"Hand off: openSkydive's agent, your key"| apps

  classDef person fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
  classDef core fill:#ede9fe,stroke:#7c3aed,stroke-width:2px,color:#3b0764
  classDef outside fill:#f3f4f6,stroke:#6b7280,stroke-width:2px,color:#111827
  class caller person
  class mcp,app core
  class apps outside
```

Turn on Settings → Privacy and safety → *Let other agents use openSkydive (MCP)*. The MCP server is the app
itself, started with `--mcp`. It talks to the running app through a socket on 127.0.0.1 that only clients
with its token can use. The command depends on how you installed openSkydive:

| Installed from | Command |
| --- | --- |
| macOS disk image | `/Applications/openSkydive.app/Contents/MacOS/openskydive --mcp` |
| Windows setup `.exe` | `%LOCALAPPDATA%\openSkydive\openskydive.exe --mcp` |
| Linux `.deb` | `/usr/bin/openskydive --mcp` |
| A checkout (`scripts/start.sh`) | `bridge/.venv/bin/openskydive-mcp`, on Windows `bridge\.venv\Scripts\openskydive-mcp.exe` |

For Claude Code on macOS:

```bash
claude mcp add openskydive -- /Applications/openSkydive.app/Contents/MacOS/openskydive --mcp
```

In PowerShell on Windows:

```powershell
claude mcp add openskydive -- "$env:LOCALAPPDATA\openSkydive\openskydive.exe" --mcp
```

On Linux, put the `.deb` command after `--`. In a checkout, run
`claude mcp add openskydive -- "$PWD/bridge/.venv/bin/openskydive-mcp"` from its folder.

For Codex, in `~/.codex/config.toml` (allow 10 minutes, because a step waits while you decide on Allow or Skip):

```toml
[mcp_servers.openskydive]
command = "/Applications/openSkydive.app/Contents/MacOS/openskydive"
args = ["--mcp"]
tool_timeout_sec = 600
```

On Windows, `command = 'C:\Users\you\AppData\Local\openSkydive\openskydive.exe'`. TOML does not expand
`%LOCALAPPDATA%`, and single quotes keep the backslashes. On Linux, `command` is `/usr/bin/openskydive`. In a
checkout, `command` is the full path of `bridge/.venv/bin/openskydive-mcp`, with no `args`.

The agent can use openSkydive in two ways:

| Way | Tools | Who decides each click |
| --- | --- | --- |
| Drive | `begin`, `observe`, `act`, `finish` | The calling agent, with its own model. No openSkydive key needed. |
| Hand off | `run_task`, `set_mode` | openSkydive's own agent, with your key. The caller gets the result. |

`task_status` and `stop` work for both. When driving, `act` takes a step title and computer-use Python code,
such as `computer.app('Mail').read()`. Each step shows in the overlay like your own, risky ones wait for your
Allow or Skip, using the mouse pauses it, and Esc Esc stops it: the agent's waiting `act` then returns
`stopped_by_user`. Only one task runs at a time, whoever started it. `--tools drive` or `--tools handoff`
after the command offers only one way.

## Updates

Once at launch and once a day after, openSkydive asks GitHub for the latest
[release](https://github.com/ThinkFlowLab/openSkydive/releases). When it is newer than the version you run, the
tray menu shows **Update available: vX.Y.Z** and Settings → Updates shows a Download button. Both open the
installer for your system in the browser, or the release page if that installer is missing. openSkydive never
installs anything itself: download the new version and install it as you did the first one. Turn the check off
in Settings → Updates → *Check for updates*.

## What leaves your computer

- **To the model provider you pick:** your task, and the screenshots and accessibility text of the apps the
  agent works in. In [Private mode](#private-mode), only steps that pass the check run. Those steps read
  screenshots and accessibility text from the one app you share. Code written to get past the check is not covered; see
  [what Private mode does not guarantee](#private-mode). With Ollama or LM Studio, model calls stay on your computer.
- **Your keys** stay in the system keychain (or your environment) and go only to the provider they belong to.
- **Notes for one app** stay on your computer and go to the model provider only with a request for that app.
  In Private mode only the shared app's notes are sent.
- **History** stays on your computer and keeps no screenshots. Private mode writes nothing to it.
- **The update check** is one GET request to `api.github.com` for the latest release, at launch and once a
  day, with a generic user agent and nothing else about you. Turn it off in Settings → Updates.
- **Voice** is turned into text by the system webview's speech recognition, where the webview has it. That
  service may send your audio to Apple (macOS) or Microsoft (Windows). Type instead to keep it local. On
  Linux, voice works only where WebKitGTK has speech recognition.

## Build the installers

### macOS app and DMG

```bash
scripts/build-dmg.sh
```

This builds `openSkydive.app` and a disk image you drag into Applications. The app includes the agent: a
portable Python 3.12 with computer-use and its helper, built by `scripts/bundle-runtime.sh` (about 4 minutes on an
Apple silicon Mac). Add `--install` to copy the app into `/Applications` straight away. Without `APPLE_SIGNING_IDENTITY`
the build is ad-hoc signed. The first time, open it, then choose Open Anyway in System Settings → Privacy &
Security.

`--universal` builds one app for Apple silicon and Intel. It has no bundled agent, because the agent is built for
one architecture. Run `scripts/start.sh` in a checkout before opening it.

### Windows setup .exe

```powershell
scripts\build-exe.ps1
```

This builds the agent (`scripts\bundle-runtime.ps1`) and a setup `.exe` in `src-tauri\target\release\bundle\nsis\`
that includes it. Add `-Install` to run it silently for the current user.

### Linux .deb

```bash
scripts/build-linux.sh
```

This builds the agent (`scripts/bundle-runtime.sh`) and a `.deb` package in
`src-tauri/target/release/bundle/deb/` that includes it. Add `--install` to install the `.deb` with apt. The script
then checks the agent inside the package. That check needs a desktop session. On a server, run the script
under `xvfb-run -a`.

The agent's AT-SPI driver runs on the system Python. The build prepares the driver for one Python version: the
system `python3` when it is 3.11 or newer, else the bundled 3.12. The `.deb` depends on that `python3` version
and on `python3-gi`, `gir1.2-atspi-2.0`, `at-spi2-core`, `libx11-6`, `libxss1` and `libxkbcommon0`. apt installs
them with it. `libxss1` lets the agent see that the mouse or keyboard was used on X11 and pause; without it, the
agent does not pause for the user.

`.github/workflows/build.yml` builds the installers for all three systems on GitHub
every night from `main`, and on demand with `gh workflow run build.yml --ref <branch>`. It attaches them to the
run as artifacts. Pushing a `v*` tag also publishes them as a GitHub Release, named
`openSkydive-macOS.dmg`, `openSkydive-Windows-setup.exe` and `openSkydive-Linux.deb`. The download buttons
above link to these names. The released Linux package needs
Python 3.12. The build machine, Ubuntu 22.04, has python3 3.10. The build therefore prepares the driver for the
bundled 3.12.

## How it is built

```
src/core/        pure TypeScript: protocol, overlay state machine, shortcuts, window rules
src/ui/          views over that state: bar, screen ink, mascot, voice
src/settings/    the Settings window
src-tauri/src/   Rust: windows, tray, hotkeys, settings, history, keychain, bridge process, MCP socket
bridge/          Python: adapts computer-use to the protocol; modes, confirmations, MCP server
protocol/        fixtures.jsonl, the one contract every language tests against
brand/           logo, app icon and menu bar glyph sources
```

## Contributing

Pull requests are welcome, and so are test results from your system. [CONTRIBUTING.md](CONTRIBUTING.md) covers
setup, the checks, where things live and how to add a language or a model provider. Start with an issue labelled
[`good first issue`](https://github.com/ThinkFlowLab/openSkydive/issues?q=is%3Aopen+label%3A%22good+first+issue%22),
or ask in [Discussions](https://github.com/ThinkFlowLab/openSkydive/discussions).

```bash
scripts/start.sh --demo  # set up a checkout and run the scripted agent: no key, clicks nothing
scripts/test.sh          # all suites: TypeScript, Rust and Python
```

`scripts/record-overlay.sh` records the demo agent and measures how the bar moves between frames, to catch
flicker (it needs ffmpeg, uv and Screen Recording permission).

To change the logo or the menu bar glyph, edit `brand/app-icon.svg` or `brand/tray-template.svg` and run
`scripts/export-icons.sh`. It renders both with transparent backgrounds and rebuilds `src-tauri/icons`.

## Acknowledgements

- [openJiuwen computer-use](https://github.com/openJiuwen-ai/computer-use) (Apache-2.0), the agent and its
  native drivers. Its harness mechanisms are described in Yu et al.,
  [arXiv:2611.36988](https://arxiv.org/abs/2611.36988).
- [Tauri](https://tauri.app), the desktop shell.
- [GUI-Actor](https://github.com/microsoft/GUI-Actor) (MIT, Copyright (c) 2025 Microsoft), the pointer head
  that `locate`'s local model code adapts (`bridge/openskydive_bridge/gui_actor*.py`), and the
  [GUI-Actor-2B-Qwen2-VL](https://huggingface.co/microsoft/GUI-Actor-2B-Qwen2-VL) weights it runs (MIT; built on
  [Qwen2-VL-2B-Instruct](https://huggingface.co/Qwen/Qwen2-VL-2B-Instruct), Apache-2.0), which are not shipped.

## Citation

If you use openSkydive in your research, please cite it. GitHub's **Cite this repository** button builds a citation
from [CITATION.cff](CITATION.cff).

```bibtex
@software{yuan2026openskydive,
  author  = {Yuan, Kai and Wang, Hongxing},
  title   = {{openSkydive}: An Open-Source Desktop Overlay for Computer-Use Agents},
  year    = {2026},
  version = {0.1.0},
  url     = {https://github.com/ThinkFlowLab/openSkydive}
}
```

If you use the agent, please also cite the openJiuwen paper:

```bibtex
@misc{yu2026hyperagents,
  title         = {Towards Hyper Agents for Long-Horizon Computer Use: Harness Mechanisms in {openJiuwen}},
  author        = {Tao Yu and Xinyu Zhang and Kwangyang Chia and Zhiwen Huang and Xiaoneng Xiang and
                   Yangkai Ding and Ruifeng Shi and Zheng Wang and Bingzheng Gan and Lan Hu and Tuo Xu and
                   Hongbo Wang and Qi Ye and Xuefeng Jin and Zhangchun Zhao},
  year          = {2026},
  eprint        = {2611.36988},
  archivePrefix = {arXiv},
  primaryClass  = {cs.AI},
  doi           = {10.48550/arXiv.2611.36988},
  url           = {https://arxiv.org/abs/2611.36988}
}
```

## License

Apache-2.0. See [LICENSE](LICENSE).

openSkydive is an independent project and is not affiliated with OpenAI.
