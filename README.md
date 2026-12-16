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

<!-- Placeholder: these links work once a GitHub Release has assets with exactly these names. -->
<p align="center">
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-macOS.dmg"><img src="brand/download-macos.svg" width="260" alt="Download openSkydive for macOS 14 or later on Apple silicon (DMG)"></a>
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-Windows-setup.exe"><img src="brand/download-windows.svg" width="260" alt="Download openSkydive for Windows x64 (setup .exe)"></a>
</p>

<p align="center"><sub>The macOS and Windows downloads arrive with the first release. Until then, and on Linux, build from
source with the quick start below.</sub></p>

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

## The macOS agent (off by default)

openSkydive has a second agent for Macs with Apple silicon, in [`agent/`](agent/README.md). A cloud model writes a
short plan for the task. A small model on your computer then finds each thing to click in the newest picture of
the window, so most steps need no call to the cloud. It is early, and it stays off until it does everything the
default agent does. The MCP *Drive* tools use the default driver either way.

To turn it on, work from a checkout (the installers do not include it) and run the macOS quick start once. Then:

```bash
uv pip install --python bridge/.venv -e "agent[planner]" "mlx-vlm>=0.3" pillow "filelock<4"
agent/native/build.sh
bridge/.venv/bin/hf download microsoft/GUI-Actor-2B-Qwen2-VL
OPENSKYDIVE_AGENT=fast scripts/start.sh
```

1. **The packages.** The first line adds the agent and the runtime of its click model to the bridge's
   environment.
2. **Two more permissions.** `agent/native/build.sh` builds two helpers. In System Settings → Privacy & Security,
   turn on **SkydiveCapture** under Screen & System Audio Recording and **SkydiveInput** under Input Monitoring.
   The first one reads the screen many times a second. The second one only listens, so that the agent stops
   when you move the mouse or press Esc.
3. **The click model.** Its weights (4.5 GB, `microsoft/GUI-Actor-2B-Qwen2-VL`) are not part of openSkydive and
   are not downloaded for you. The third line puts them in
   `~/.cache/huggingface/hub/models--microsoft--GUI-Actor-2B-Qwen2-VL` (or under `HF_HOME` if you set it). Until
   they are there, a task stops at once and shows this command.
4. **The key.** The planner uses the provider and the model from Settings → Models, with the same key as the
   default agent (OpenRouter by default).

`OPENSKYDIVE_AGENT=computer-use`, or no value, runs the default agent. Name the app in the task ("in
Calculator"), or set `OPENSKYDIVE_FAST_APP`; otherwise the agent works in the app that is in front.

What was measured, on one Apple silicon Mac, with few runs:

| Test | This agent | Default agent |
| --- | --- | --- |
| Click a blue square that moves on a 16×16 grid, 60 seconds | 147 correct clicks a minute, 396 ms mean reaction, 98.7% correct | 23 a minute, 2552 ms, no miss |
| "Compute 12 times 7 in Calculator", through the bridge | 8 of 8, 7.5 s median | 3 of 3, 12.5 s median |
| Fill and submit a test web form, through the bridge | 5 of 5, 21.8 s median | 3 of 3, 13.6 s median |

The two agents used different models: Claude Sonnet 5.5 as this agent's planner, Claude Haiku 5.5 for the
default agent. In the click test, this agent's local model decided every click. On a second run the default
agent wrote its own loop that finds the square by its colour, and reached 80 clicks a minute with no model call
per click. That is a different method, so it is not in the table. The form test had the form's window and an
empty new-tab window. With five browser windows open, this agent finished 1 run of 5. In the other four it stopped and asked which window has
the form.

Keep in mind:

- It has been checked on Calculator and one test web form only. On the form it was slower than the default
  agent, and with several browser windows open it mostly stopped to ask which one to use.
- Whether the click model finds a target depends on the words the planner uses for it. A target it does not
  find sends the task back to the planner.
- A click at a spot under the overlay's pill lands on the pill. Use the menu bar popover or the mascot if the
  app you work in sits under the pill.
- The packages add about 650 MB to the bridge's environment, measured on the runtime the installers bundle. The
  weights are another 4.5 GB.
- Each planner call sends the task, the accessibility tree of the chosen window and a scaled-down screenshot of
  it to your model provider. When an app has several windows, the titles of all of them go too, hidden and
  minimised ones included. A title can hold private text, such as a mail subject.
- When the planner needs to ask you something, the task ends with the question as its result. Answer with a
  follow-up.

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

### How sure is "asks first"?

openSkydive judges whether a step is risky only from the words the agent uses to describe it. This catches most
risky steps and misses some. For a hard guarantee, turn on Settings → Privacy and safety → *Ask before every
click or keystroke*. With it on, every step that changes anything waits for you.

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
| Linux AppImage | `/path/to/openSkydive.AppImage --mcp` |
| A checkout (`scripts/start.sh`) | `bridge/.venv/bin/openskydive-mcp`, on Windows `bridge\.venv\Scripts\openskydive-mcp.exe` |

For Claude Code on macOS:

```bash
claude mcp add openskydive -- /Applications/openSkydive.app/Contents/MacOS/openskydive --mcp
```

In PowerShell on Windows:

```powershell
claude mcp add openskydive -- "$env:LOCALAPPDATA\openSkydive\openskydive.exe" --mcp
```

On Linux, put the `.deb` or AppImage command after `--`. In a checkout, run
`claude mcp add openskydive -- "$PWD/bridge/.venv/bin/openskydive-mcp"` from its folder.

For Codex, in `~/.codex/config.toml` (allow 10 minutes, because a step waits while you decide on Allow or Skip):

```toml
[mcp_servers.openskydive]
command = "/Applications/openSkydive.app/Contents/MacOS/openskydive"
args = ["--mcp"]
tool_timeout_sec = 600
```

On Windows, `command = 'C:\Users\you\AppData\Local\openSkydive\openskydive.exe'`. TOML does not expand
`%LOCALAPPDATA%`, and single quotes keep the backslashes. On Linux, `command` is `/usr/bin/openskydive` or the
AppImage path. In a checkout, `command` is the full path of `bridge/.venv/bin/openskydive-mcp`, with no `args`.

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

## What leaves your computer

- **To the model provider you pick:** your task, and the screenshots and accessibility text of the apps the
  agent works in. With Ollama or LM Studio, model calls stay on your computer.
- **Your keys** stay in the system keychain (or your environment) and go only to the provider they belong to.
- **History** stays on your computer and keeps no screenshots.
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

### Linux .deb and AppImage

```bash
scripts/build-linux.sh
```

This builds a `.deb` package and an AppImage in `src-tauri/target/release/bundle/`. Add `--install` to install
the `.deb` with apt. The app runs the agent from this checkout. Run `scripts/start.sh` once before the first
launch.

When Actions is turned on, `.github/workflows/build.yml` builds the installers for all three systems on GitHub
and attaches them to the run as artifacts. Pushing a `v*` tag also publishes the macOS and Windows installers as
a GitHub Release, named `openSkydive-macOS.dmg` and `openSkydive-Windows-setup.exe`. The download buttons above
link to these names. The release has no Linux installer, because the Linux build has no bundled agent and runs
the agent from the checkout it was built in.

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

Pull requests are welcome. Every part with a decision in it is tested:

```bash
scripts/test.sh          # all suites: TypeScript, Rust and Python
scripts/test-live.sh     # the real agent and model: a dry run on your screen and a refused key
```

`test-live.sh` needs `OPENROUTER_API_KEY`, the macOS permissions and a few cents of credit.
`scripts/record-overlay.sh` records the demo agent and measures how the bar moves between frames, to catch
flicker (it needs ffmpeg, uv and Screen Recording permission).

To change the logo, edit `brand/app-icon.svg`, export it to `brand/app-icon.png` at 1024 px and run
`npx tauri icon brand/app-icon.png -o src-tauri/icons`.

## Acknowledgements

- [openJiuwen computer-use](https://github.com/openJiuwen-ai/computer-use) (Apache-2.0), the agent and its
  native drivers. Its harness mechanisms are described in Yu et al.,
  [arXiv:2611.36988](https://arxiv.org/abs/2611.36988).
- [Tauri](https://tauri.app), the desktop shell.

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
