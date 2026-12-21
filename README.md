<p align="center">
  <img src="brand/banner.svg" width="840" alt="openSkydive. Command your desktop as fast as you can say it. Any model. 10x faster than traditional computer-use agents.">
</p>

# openSkydive: the open-source alternative to OpenAI Skydive

**openSkydive is a free desktop agent for macOS, Windows and Linux.** Say or type a task, and an agent clicks
and types through your apps to do it. Use any model, including one that runs on your own computer with Ollama
or LM Studio. Claude Code, Codex, Cursor and other MCP clients can drive it too.

https://github.com/user-attachments/assets/86c48cc8-d33d-4a9b-8b21-6c6cd51c13e8

<p align="center"><sub>openSkydive in 90 seconds. The click test runs in real time. The four tasks are the scripted demos below, sped up. The narration is AI-generated.</sub></p>

<p align="center">
  <b><a href="#download">Download</a></b> ·
  <a href="#what-it-can-do">Demos</a> ·
  <a href="#openskydive-vs-traditional-computer-use-agents">vs. traditional agents</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#openskydive-vs-openai-skydive">Compare with OpenAI Skydive</a> ·
  <a href="#frequently-asked-questions">FAQ</a> ·
  <a href="#use-it-from-other-agents-mcp">MCP</a> ·
  <a href="https://thinkflowlab.ai/openskydive/">Website</a>
</p>

<p align="center">
  <a href="https://github.com/ThinkFlowLab/openSkydive/actions/workflows/build.yml"><img src="https://github.com/ThinkFlowLab/openSkydive/actions/workflows/build.yml/badge.svg" alt="Build installers"></a>
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest"><img src="https://img.shields.io/github/v/release/ThinkFlowLab/openSkydive?label=alpha&color=orange" alt="Latest alpha release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="License: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 or later">
  <img src="https://img.shields.io/badge/Windows-supported-0078D4?logo=windows" alt="Windows">
  <img src="https://img.shields.io/badge/Linux-X11-FCC624?logo=linux&logoColor=black" alt="Linux, X11 sessions">
  <img src="https://img.shields.io/badge/MCP-server-6E56CF" alt="MCP server">
</p>

## Download

<p align="center">
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-macOS.dmg"><img src="brand/download-macos.svg" width="260" alt="Download openSkydive for macOS 14 or later on Apple silicon (DMG)"></a>
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-Windows-setup.exe"><img src="brand/download-windows.svg" width="260" alt="Download openSkydive for Windows x64 (setup .exe)"></a>
  <a href="https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/openSkydive-Linux.deb"><img src="brand/download-linux.svg" width="260" alt="Download openSkydive for Linux x64 (.deb)"></a>
</p>

| System | First launch |
| --- | --- |
| macOS 14 or later, Apple silicon | Drag openSkydive to Applications and open it. The app is not signed with an Apple Developer ID yet, so macOS blocks it once: choose **Open Anyway** in System Settings → Privacy & Security. |
| Windows x64 | SmartScreen warns because the installer is unsigned. Choose **More info → Run anyway**. |
| Linux x64 | `sudo apt install ./openSkydive-Linux.deb`. It needs an X11 session and a system whose python3 is 3.11 to 3.14, such as Ubuntu 24.04 or 26.04 or Debian 12 or 13. [More on Linux](docs/linux.md) |

Check a download against the latest release's
[SHA256SUMS](https://github.com/ThinkFlowLab/openSkydive/releases/latest/download/SHA256SUMS): save it next to
the installer and run `sha256sum -c --ignore-missing SHA256SUMS` (macOS:
`shasum -a 256 -c --ignore-missing SHA256SUMS`). `--ignore-missing` skips the installers for the other systems,
which you did not download. On Windows, run
`Get-FileHash openSkydive-Windows-setup.exe -Algorithm SHA256` in PowerShell and compare the hash it prints
with the `openSkydive-Windows-setup.exe` line in `SHA256SUMS`. The comparison ignores case:
`Get-FileHash` prints capital letters and `SHA256SUMS` has small letters.

[All releases](https://github.com/ThinkFlowLab/openSkydive/releases) · [Run from source](#run-from-source) · [Build the installers yourself](docs/building.md)

openSkydive is a small glass overlay at the top of your screen. Press **⌥Space** (Windows and Linux: **Ctrl+Shift+Space**),
say or type a task, and an agent clicks and types through your apps to do it. The pill shows each step as it
happens. **Esc Esc** stops it at any time.

The agent is openSkydive's own (v2), built on openJiuwen's `DeepAgent` and the native drivers of
[openJiuwen computer-use](https://github.com/openJiuwen-ai/computer-use). It reads each app's accessibility tree
and screenshots, then clicks and types through those drivers. You pick the model.
Its harness is described in [Towards Hyper Agents for Long-Horizon Computer Use](https://arxiv.org/abs/2611.36988)
(Yu et al., 2026).

## openSkydive vs. traditional computer-use agents

A traditional computer-use agent calls the model once for every click or keystroke: take a screenshot, ask the
model, act, and again. openSkydive's agent can carry out several steps in one model call, and with the
[local model](#the-agent-and-the-local-model-opt-in) installed it clicks a moving target by itself. Below, the left
side is openSkydive's classic agent ([v1](docs/jiuwen-agent.md#the-classic-agent-v1)), which works the traditional
way. The right side is openSkydive's agent. Both use Claude Haiku 5.5 through OpenRouter.

<p align="center"><img src="assets/demo/vs-click-test.gif" width="100%" alt="Side by side on Linux: the traditional agent clicks a moving blue square 10 times in one minute, openSkydive 218 times."></p>

<p align="center"><sub>Click the blue square every time it moves. In one minute: 10 clicks for the traditional agent, 218 for openSkydive. Sped up 3.5 times. In repeated runs on Linux: 11 to 13 against 199 to 221.</sub></p>

<p align="center"><img src="assets/demo/vs-inbox.gif" width="100%" alt="Side by side on macOS: both agents archive the unread tickets in a 40-ticket inbox; openSkydive finishes first."></p>

<p align="center"><sub>Archive every unread ticket in a 40-ticket inbox. openSkydive: 57 seconds and 11 model calls. The traditional agent: 98 seconds and 18 model calls. One run each, sped up. Over repeated runs the gap changes, and on macOS it closes: see Benchmarks.</sub></p>

More runs and the method are in [Benchmarks](docs/benchmarks.md#results-at-a-glance).

## What it can do

These are recordings of the real agent with Claude Haiku 5.5 through OpenRouter. Parts are sped up, and the key
moments are held and enlarged. In some takes the recording script answered the agent's question in the person's
place.

<table>
  <tr>
    <th width="50%">Say what you want done</th>
    <th width="50%">Ask before paying</th>
  </tr>
  <tr>
    <td><img src="assets/demo/real-hotkey-form.gif" width="100%" alt="Option+Space opens the bar, the task is typed, the screen edge turns blue while the agent fills in a form, and it asks before it submits."></td>
    <td><img src="assets/demo/real-ask-first.gif" width="100%" alt="The agent fills in a supplier payment and asks Pay invoice INV-2041 before it presses Pay now."></td>
  </tr>
  <tr>
    <td>Press ⌥Space and type the task. The screen edge is blue while the agent works and amber while it waits for you.</td>
    <td>Before it pays, sends or deletes, the agent asks and waits for your answer.</td>
  </tr>
  <tr>
    <th>Touch the mouse to pause</th>
    <th>Driven by Claude Code over MCP</th>
  </tr>
  <tr>
    <td><img src="assets/demo/real-pause-stop.gif" width="100%" alt="The person moves the mouse, the agent pauses, resumes when asked, and Esc Esc stops it."></td>
    <td><img src="assets/demo/real-mcp.gif" width="100%" alt="Claude Code fills in a form through openSkydive's MCP tools, and Esc Esc stops its second task."></td>
  </tr>
  <tr>
    <td>Move the mouse or press a key and the agent pauses. Resume when you are ready. Esc Esc stops it.</td>
    <td>Claude Code starts tasks through openSkydive's MCP tools. Esc Esc stops them too.</td>
  </tr>
</table>

<p align="center"><img src="assets/demo/real-everyday.gif" width="100%" alt="Five everyday tasks on Linux: archive unread mail, work out 12 times 7 in a calculator, fill in and submit a form, download a report when it is ready, and draw and drag on a whiteboard."></p>

<p align="center"><sub>Not just clicking squares: an inbox, a calculator, a form, a report download and a whiteboard, on Linux. Sped up.</sub></p>

### Longer workflows (scripted)

Each clip is a short slice of a long workflow from [OSWorld 2.0](https://osworld-v2.xlang.ai/), a benchmark of
computer-use tasks. These are scripted demos. The steps play from a script in `scripts/demo-grid/`. The pill is drawn
larger than in the app so it stays readable.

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

1. **Install** openSkydive from the [downloads](#download) and open it.
2. **Give it what it needs.** A window asks for two things, and skips any you already have:
   - **Permissions** (macOS only): Accessibility and Screen Recording. The window opens System Settings at the
     right place; turn on **Jiuwen CUA**, the helper openSkydive sees and clicks through.
   - **A model key.** The default model, `openrouter/anthropic/claude-haiku-5.5`, needs an OpenRouter key. Paste
     it there and it goes to the system keychain. Ollama and LM Studio need no key: pick one in Settings →
     [Models](#models).
3. **Ask.** Press **⌥Space** (Windows and Linux: **Ctrl+Shift+Space**), then say or type a task. **Esc Esc**
   stops it at any time.

Open that window again any time from the menu bar: **Permissions and key…** If something does not work,
[check your setup](#check-your-setup).

### Run from source

#### macOS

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

#### Windows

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

#### Linux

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

The window that opens asks only for a model key. The overlay, voice and Guide mode differ a little on Linux:
see [openSkydive on Linux](docs/linux.md).

## openSkydive vs. OpenAI Skydive

Both let you control your desktop by voice or text. With openSkydive you choose the system, the model and how
much the agent may do.

| | openSkydive | OpenAI Skydive |
| --- | --- | --- |
| Systems | macOS 14 or later, Windows x64 and Linux x64 (X11) | The ChatGPT desktop app for Mac, on macOS 26 or later |
| Access | Free under [Apache-2.0](LICENSE), with no account. You pay your model provider; a model on your own computer costs nothing. | ChatGPT Pro, except in the EEA, the United Kingdom and Switzerland, or a Business Premium seat. Not included in ChatGPT Plus. |
| Models | Any: OpenRouter, Anthropic, OpenAI, Google, Ollama, LM Studio or an OpenAI-compatible server | OpenAI's models |
| Source code | Open. You can read it, change it and fork it. | Closed |
| What the model gets | Your task, and the accessibility text and screenshots of the apps the agent works in, or of one app in [Private mode](#private-mode) | Live video of your screen and audio from your microphone in voice mode |
| Before risky steps | Tries to ask before sending, deleting or paying. Dry run, Guide and *Ask before every click or keystroke* limit it further. | Asks before it sends a message or shares sensitive information |

On macOS, the opt-in [Cloud voice](docs/live-voice.md) switch lets you interrupt a spoken reply and
change a running task. Choose Gemini or Qwen before turning it on. Both require the matching provider credentials and two local speech models.
The [GPT-Live-1.2 preview](docs/live-voice.md#gpt-live-12-preview) lets you speak over replies and ask about
your screen in a one-minute conversation. Desktop commands still go through the task bar.

Details for OpenAI Skydive are from OpenAI's [access guide](https://learn.chatgpt.com/docs/features/skydive),
[Mac guide](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) and
[announcement](https://openai.com/index/meet-skydive/), as of December 2026.

## Features

- **Built for long tasks.** The agent reads each app's accessibility tree as well as screenshots, and its
  harness is made for long work across several apps ([paper](https://arxiv.org/abs/2611.36988)).
- **Voice or text.** Speak while the bar is open, or type. A finished sentence starts the task.
- **Three modes.** Act does the task. Dry run shows each step and clicks nothing. Guide shows you each step to
  do yourself.
- **Asks before risky steps.** Before sending, deleting or paying, the agent asks and waits for you. See
  [How sure is "asks first"?](#how-sure-is-asks-first)
- **Stop and pause.** Esc Esc stops the task. Touching the mouse or keyboard just before the agent acts pauses
  it.
- **Change course mid-task.** Type in the panel while it works ("not 30, make it 20") and press Enter: the agent
  reads it before its next step. Clicking and typing in the panel is using the mouse and keyboard, so the agent
  usually pauses meanwhile: press Resume once you have sent it. A question open then is withdrawn and asked again
  only if still needed, and so is a guide's pointers. Words the agent did not get to before it finished come back
  to the box. Retry, a follow-up and the history keep the changes it read. The classic agent cannot do this and
  says so: stop it and start again.
- **Any model.** OpenRouter, Anthropic, OpenAI, Google, Ollama, LM Studio, or any OpenAI-compatible server.
- **MCP server.** Claude Code, Codex, Cursor and other MCP clients can start tasks that show in the overlay.
- **Three looks.** A pill at the top of the screen, a menu bar popover, or Beebou the mascot in a corner.
- **Local history.** Finished tasks are listed on your computer, with no screenshots.
- **Private mode.** The agent sees and acts in one app you pick. See [Private mode](#private-mode).

## Coming soon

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

If you touch the mouse or keyboard while the agent works, it pauses within a moment. The bar says so, and
**Resume** (or ⌘P in the panel) continues. What you pressed to start the task or to resume doesn't count, and neither do
the agent's own clicks. While the agent is in the middle of one of its own steps, your input cannot be told apart from
its clicks and keys: if you keep going, it pauses once that step ends; to stop it at once, press **Esc Esc**. Turn it
off in Settings → Privacy and safety.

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

Before each step runs, openSkydive checks the step's code and refuses any use of the desktop outside the app
you picked. It is a check on the code's text, not a sandbox: code written to get past it could still reach
another app, and whatever the shared app shows goes to the model.
[What the check refuses, and what Private mode does not guarantee](docs/private-mode.md)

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
| Demo (`demo/scripted`), a scripted task | none; no model runs, nothing is sent over the network, and nothing is clicked |

Error text in the overlay, in History and in the bridge's log shows `[redacted]` in place of a key. The bridge
replaces the value of each variable above (8 characters or longer), and anything shaped like a key: a value of 16
or more characters, with a digit, after `Bearer`, after `sk-`, or after a name such as `key`, `apikey`, `api_key`,
`x-api-key` or `access_token` followed by `=` or `:`. It also replaces the password in a
`user:password@` URL. openJiuwen writes no log files of its own; its log lines go to the bridge's log.

### The agent, and the local model (opt-in)

Tasks run with the jiuwen agent (v2), assembled on openJiuwen's `DeepAgent`. It takes a new instruction in the
middle of a task without starting it over, and besides `computer_use` (a few lines of code against the driver)
it has `run_plan`, which carries out several steps in one app in one model call, each with its own check. The
agent openSkydive used before (v1, the classic agent) is one setting away:
[what it is, how to switch back, and when](docs/jiuwen-agent.md#the-classic-agent-v1). On the same tasks v2
succeeded about as often as v1 with fewer model calls, and on a 40-ticket inbox took about half the time on
Linux and Windows (a few runs each: a direction, not a measurement). With the local model it clicked about 140 to
220 targets a minute in the click test, where v1 managed 11 to 16 ([Benchmarks](docs/benchmarks.md#results-at-a-glance)).

With a vision model that runs on this computer (GUI-Actor-2B, off by default, about 4.5 GB, not shipped), the
agent can also find a described target such as "the third star" in a window (`locate`), and click the
same kind of target again and again (`watch_and_click`). Today the local model helps with that repeated clicking
only: in everyday tasks the cloud model has not called it in any test so far, so it does not make them faster
yet; that is planned for a later version. On macOS, clicking a target that moves inside an area
uses the screen stream, a small native program that keeps the newest frame of the window in shared memory for the
local model. It writes no file and records no video; it asks for Screen Recording because macOS puts reading the
screen's pixels under that permission. The macOS app for Apple silicon includes the screen stream (the first time
it is used, the app copies it to `~/Library/Application Support/openSkydive/` and runs it from there, so macOS
lists it as `OpenSkydiveScreenStream` for Screen Recording) and what runs the model; you download the model's files yourself (about 4.5 GB, into the Hugging Face cache), with the one
command in [docs/local-model.md](docs/local-model.md#2-download-the-files-about-45-gb-at-the-pinned-revision).
The Windows and Linux installers include neither the model's files nor PyTorch, which only the local model uses.
[docs/local-model.md](docs/local-model.md#with-the-installed-app) gives the steps for both: PyTorch into the
installed app's own runtime, then the same download. The Windows steps were run on an installed app; the Linux
steps have not been verified yet.

[The agent (v2), the classic agent (v1), `locate` and `watch_and_click`](docs/jiuwen-agent.md) · [The local model's settings and limits](docs/local-model.md)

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

For Claude Code on macOS:

```bash
claude mcp add openskydive -- /Applications/openSkydive.app/Contents/MacOS/openskydive --mcp
```

For Codex, in `~/.codex/config.toml` (allow 10 minutes, because a step waits while you decide on Allow or Skip):

```toml
[mcp_servers.openskydive]
command = "/Applications/openSkydive.app/Contents/MacOS/openskydive"
args = ["--mcp"]
tool_timeout_sec = 600
```

[The command for Windows, Linux and a checkout](docs/mcp.md)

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
  [what Private mode does not guarantee](docs/private-mode.md#what-private-mode-does-not-guarantee). With Ollama or LM Studio, model calls stay on your computer.
- **With Codex CLI as the provider** (`codex/<model>`), the same task, screenshots and accessibility text go to
  OpenAI through your own Codex login (a ChatGPT plan or the key Codex was given), by the `codex app-server` that
  openSkydive starts. openSkydive never reads or stores that login. Codex gets only openSkydive's two tools (look
  and act, each checked like every other step): no shell, no files and none of its own tools or MCP servers. Its
  threads are ephemeral (Codex is asked not to keep them). Codex may keep its own logs under `~/.codex`.
- **Your keys** stay in the system keychain (or your environment) and go only to the provider they belong to.
- **Notes for one app** stay on your computer and go to the model provider only with a request for that app.
  In Private mode only the shared app's notes are sent.
- **History** stays on your computer and keeps no screenshots. Private mode writes nothing to it.
- **Demo recordings** are opt-in developer files. Running the Linux demo with `--record-cassettes`
  sends synthetic tasks to OpenRouter and writes model replies and request fingerprints under
  `qa/demo/cassettes/`. These replies may quote screen text. Review them before sharing.
  Replay uses a local server and does not call a model service.
- **Run logs** of the agent stay on your computer: one JSONL file per task, the latest 20, in the `runs` folder of
  openSkydive's application data (`~/Library/Application Support/dev.thinkflowlab.openskydive/runs` on macOS). They hold timings and step kinds, not your task, window titles, trees or code; typed
  text only by its length. `OPENSKYDIVE_RUN_LOGS=off` turns them off.
- **What uninstalling leaves** on Windows: the run logs in `%APPDATA%\dev.thinkflowlab.openskydive` (ticking
  "Delete the application data" in the uninstaller removes them), any PyTorch you added for the local model in
  `%LOCALAPPDATA%\openSkydive\bridge` ([how to remove it](docs/local-model.md#with-the-installed-app)), and the
  local model's files in the Hugging Face cache, which other programs share. The webview's own data
  (`EBWebView`, about 30 MB in `%LOCALAPPDATA%\dev.thinkflowlab.openskydive`) goes with the app.
- **Text recognition on Linux** (`watch_and_click` and `locate`'s check, with the `local-ocr` extra) runs on your
  computer (RapidOCR); the window pictures it reads are not sent anywhere by it. The text it finds is used as the
  driver's own recognition is on macOS and Windows: in the answers the agent's model gets.
- **The screen stream** (the area mode of `watch_and_click`, where its helper is built: macOS, Linux under
  X11, and Windows) keeps the pixels of the one window it clicks in shared memory on your computer while it
  runs. The memory is removed when the stream stops. Nothing of it is sent anywhere. On Linux it asks the X
  server for that window's pixels and the app in front, and needs no permission; the .deb installs it beside the
  bridge, in `/usr/lib/openSkydive/bridge/screen-stream-linux`. On Windows it captures the
  screen at that window's place with Windows.Graphics.Capture, into a named mapping of your login session that
  other users cannot open, and needs no permission; Windows draws a yellow border around the captured screen
  while it runs.
- **Other agents through MCP** (off until you turn on *Let other agents use openSkydive (MCP)*) talk to the app
  through a socket on 127.0.0.1. Whatever they get also goes to their own model provider. Of a task any agent
  started, every connected agent gets the step titles, the question a step waits on, why the task paused, and the
  summary or failure. Step titles and reasons are written from what is on your screen, so they can name what is
  there. An agent that drives also gets the screenshots and text its own steps return. openSkydive's MCP server
  takes keys and paths out of those titles, questions, reasons, summaries and failures, but only the paths: a
  path in your user folder becomes `~` plus the rest (`~/Documents/Q3 report.pdf` still names the folder and
  file), and any other path keeps its last part (`…/plan.txt`). Your name anywhere else, such as in a window
  title or an email address on screen, goes out as it is. A program that reads the app's token and talks to the
  socket itself gets the full paths. Of a task you
  started yourself, an agent learns only that the task is working, waiting for you, paused or over. No agent gets
  the picture or window text shown with a question, where a guide mark sits on your screen, what voice heard, or
  the keys you use.
- **The update check** is one GET request to `api.github.com` for the latest release, at launch and once a
  day, with a generic user agent and nothing else about you. Turn it off in Settings → Updates.
- **Start at login** is in Settings → Appearance and is off by default. Turning it on adds a login item for your
  account only, and turning it off removes it. On Windows the item is the value `openSkydive` under
  `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`. Where Windows already has the key
  `HKEY_CURRENT_USER\...\Explorer\StartupApproved\Run`, which Task Manager's "Startup apps" reads, turning it on
  also writes a value `openSkydive` there that marks the item enabled; that value stays after you turn it off. On
  macOS it is the file `~/Library/LaunchAgents/openSkydive.plist`, on Linux the file
  `~/.config/autostart/openSkydive.desktop`. Nothing about it is stored in openSkydive's own files or sent
  anywhere.
- **Voice** on macOS is turned into text by the system speech recogniser on your Mac only. If your language
  cannot be recognised on the Mac, voice is off and nothing is sent. On Windows, with a Whisper model on your
  computer ([local voice](docs/local-voice.md)), Whisper transcribes audio locally. With the mic on, it keeps
  listening during a task except while an approval is open. Spoken tasks and changes go to the selected agent
  just like typed instructions. Audio stays on your computer. Without the model the webview's speech recognition
  may send your audio to Microsoft. Type instead to keep it local. On Linux, voice works
  only where WebKitGTK has speech recognition.
- **The Qwen brain** is off by default: only `OPENSKYDIVE_BRAIN=qwen-omni` in the bridge's launch environment turns
  it on, and it replaces the jiuwen agent's configured model for desktop tasks. Each action of a task then sends
  the request and what the action read back, the app's window tree as text and a screenshot of that app's window,
  to the selected Alibaba Cloud workspace at `{workspace}.{region}.maas.aliyuncs.com` over WebSocket
  (`qwen3.8-omni-flash-realtime`, `DASHSCOPE_API_KEY` in the Authorization header, `DASHSCOPE_WORKSPACE_ID` and
  `DASHSCOPE_REGION` as for Cloud voice). Each screenshot rides on 0.2 s of silence, because the realtime API takes
  pictures only with audio; no microphone audio is sent by the brain. Every action still runs through the jiuwen
  agent's computer-use tool and asks first as any model's would. Spending stops at `OPENSKYDIVE_BRAIN_CAP_USD`
  (0.5 dollar by default) per bridge run.
- **Cloud voice** is off by default. Only you can start it from the panel before a task. Closing the overlay or
  choosing Private mode stops it. The microphone and both picture permissions require separate choices.
- **GPT-Live-1.2 preview** (macOS, `scripts/start.sh --gpt-live`). The bridge uses `OPENAI_API_KEY` to open a
  session at `https://api.openai.com/v1/live/sessions`. WebRTC negotiation includes local network candidates.
  Once connected, OpenAI receives continuous microphone audio, including silence, background speech and short
  commands. With picture sharing enabled, OpenAI also receives up to one frame per second from the task's
  latest window picture or a fresh whole-screen capture when idle. Each scope has its own switch, off by default.
  The local Silero detector cuts playback and pauses a running task when you speak. Resume it manually.
  The launch script fetches optional packages from PyPI, including Silero weights in `build/silero/` if missing.
  The model has no desktop tools. The bridge reserves $0.05 for audio or $0.07 with video in the same hourly
  ledger described below, even if you stop early. The preview ends after 60 seconds including connection time.
  See [setup and the optional synthetic test](docs/live-voice.md#gpt-live-12-preview).
- **Gemini and Qwen** require both local models described below, so when you start speaking is never
  told by loudness alone, and a short holding word (停, 等一下, wait, pause…) is acted on here and never sent, also on a
  slow connection or when the local recognizer fails. Other short commands (继续, 取消, continue, cancel) go to the
  model like any sentence, with the hands held. While it is on, the panel and the pill say so in orange with what it
  has cost. Closing the overlay turns it off. On macOS this uses microphone permission. Local dictation stops
  during Cloud voice. An AVAudioEngine with voice processing enabled records and plays replies together.
  Speech detected locally cuts off playback and holds the task. By default this voice stream sends no desktop
  pictures; the two picture switches below are off unless you tick them before turning voice on.
  A desktop task still uses its own configured model and sharing rules.
  - *Where:* Qwen sends speech to the selected Alibaba Cloud workspace at
    `{workspace}.{region}.maas.aliyuncs.com` over WebSocket with `DASHSCOPE_API_KEY` in the Authorization header.
    Set `DASHSCOPE_WORKSPACE_ID` and `DASHSCOPE_REGION` (`cn-beijing` or `ap-southeast-1`) in the launch environment.
    The model is `qwen3.8-omni-flash-realtime`. DashScope transcribes speech and receives tool results.
    If you speak over a Qwen reply, the bridge asks DashScope to cancel that reply as soon as speech is
    detected. This signals the interruption even for a local pause. The pause words and audio stay on your Mac.
    Qwen receives the task state (idle or running) with each reply request. With `voice_screen` on (below), while a
    task runs, it also gets before a sentence a status line with the task's step count and the title of its last
    step (written by the task's model from what is on your screen, so it can name what is there). Prior session summaries stay local for Qwen. [Limits and pricing](docs/qwen-omni-live.md).
  - *Where:* By default, Google's Gemini Live API, over one WebSocket to `generativelanguage.googleapis.com`, with your
    `GEMINI_API_KEY` in the request header only. It is billed to that key. Only `gemini-4-live`, whose prices the
    bridge knows, is used.
  - *What:* your voice as 16 kHz mono audio for each sentence that is not a holding word: from 300 ms before your
    Mac hears you start (so the first syllable is whole) to about 500 ms after you stop (the quiet that ends the
    sentence), and nothing between sentences. Short status lines (a task is running, paused) and the answers to the model's own calls.
    When a connection opens again, the task's state and the text of what you said earlier while it was on (made on
    your Mac; the server keeps no session; forgotten when the task ends or Cloud voice goes off). Holding words
    ("停一下", "暂停", "wait") are recognised on your Mac and are not sent; "继续" and "cancel" are sent. When you start
    speaking is told on your Mac by the Silero VAD model (`silero_vad.onnx`), and short commands by a local speech
    model, both read from `~/.cache/openskydive/voice/` (or `OPENSKYDIVE_VAD_MODEL`, `OPENSKYDIVE_VOICE_MODEL`); the
    bridge does not download them.
  - *Pictures with a sentence while a task runs* (`voice_screen` on `set_live_voice`, Qwen only, off unless the
    overlay sends it): with each sentence that goes to the model, at most one picture: the newest picture the task's
    own model was given (a window the task may see, or a part of one), scaled down to fit 640x360 and sent as a JPEG
    (about 8-40 KB). No new capture is made; with a local task model, this is the first time that picture leaves
    your computer. Not while the task is paused, never in Private mode or while one app is shared, never for a
    holding word kept on your computer, and nothing between sentences.
  - *Pictures with a sentence while no task runs* (`voice_screen_idle`, a switch of its own, Qwen only, off unless
    the overlay sends it): when you speak with no task running, one read of the whole screen through the computer-use driver,
    made when your Mac hears you start, scaled down to fit 960x540 and sent as a JPEG (about 15-40 KB) with that
    sentence only. It
    shows whatever is on your screen, other apps included. Never in Private mode or while one app is shared (Cloud
    voice cannot be on then), never for a holding word, nothing between sentences, nothing while the microphone is
    off. Only the overlay's own switch line carries either switch; no remote action, MCP tool or voice intent can
    turn them on, and turning Cloud voice off forgets both. With Gemini both are ignored. In the panel they are two
    boxes under the Cloud voice switch, shown when Qwen is chosen and every app is shared (cleared in Private mode),
    unticked each time, each with a line saying what goes; they are read when you click Cloud voice on and cannot be
    changed while it is on.
  - *When:* the microphone stays on while Cloud voice is enabled, including during replies. Audio leaves
    the computer only for detected speech after local command checks. The
    connection closes after 60 seconds with nothing said and opens again when you next speak.
  - *Cost cap:* $5.00 in any rolling hour. The bridge checks before sending more and turns off at the limit.
    Billing arrives after each reply, so the final reply can exceed the remaining budget. A reply whose
    cost the server does not report is counted as $0.05, several times what one costs. What it spent is kept on
    your computer, amounts and times only, in `live-voice-spend.jsonl` in openSkydive's application data
    (`~/Library/Application Support/dev.thinkflowlab.openskydive/` on macOS), so a restart does not reset it.
  - Run logs record that a sentence was heard and what was done, with text lengths, never your words.

## Check your setup

`--doctor` prints one line per thing the agent needs, marked `ok`, `missing` or `warn`, then a numbered list
of fixes. It prints the names of keys and where it found them, never the keys. Add `--ping` to send the chosen
model one short request as well.

```bash
/Applications/openSkydive.app/Contents/MacOS/openskydive --doctor
```

[The command on Windows, on Linux and in a checkout, and what it checks](docs/setup-check.md)

## Frequently asked questions

### Is openSkydive free?

Yes. The app is open source under Apache-2.0 and needs no account. You pay only the model provider you pick. A
model that runs on your own computer through Ollama or LM Studio costs nothing.

### Does it work on Windows and Linux?

Yes. There are installers for Windows x64, for Linux x64 and for Macs with Apple silicon on macOS 14 or later.
Linux needs an X11 session: on Wayland the agent can read apps, but it can't take screenshots, click or type.
OpenAI Skydive runs only in the ChatGPT desktop app for Mac.

### Do I need a ChatGPT subscription?

No. openSkydive does not use ChatGPT. Use a key from OpenRouter, Anthropic, OpenAI or Google, or a model on
your own computer with no key. See [Models](#models).

### Can it run with a local model?

Yes. Pick Ollama or LM Studio in Settings → Models, and model calls stay on your computer. Voice is separate:
on macOS it stays on your Mac; on Windows the speech recognition may send your audio to Microsoft. Type the task
to keep it local. See
[What leaves your computer](#what-leaves-your-computer).

### Can I try it without a key?

Yes. Pick **Demo** in Settings → Models, or in the Permissions and key window when no key is found. It plays a scripted task: no model runs, nothing is sent over the network, and nothing is clicked. From a checkout, `scripts/start.sh --demo` does the same.

### Will it click something I did not want?

It can make mistakes. The agent tries to ask before sending, deleting or paying, and that check misses some
risky steps. For a hard guarantee, turn on *Ask before every click or keystroke*. Dry run shows each step and
clicks nothing, and **Esc Esc** stops a task at any time. See [How sure is "asks first"?](#how-sure-is-asks-first)

### Can Claude Code, Codex or Cursor use it?

Yes. openSkydive is an MCP server. Another agent can drive each click itself, or hand a whole task to
openSkydive's agent. Each step shows in the overlay, and risky ones wait for your Allow or Skip. See
[Use it from other agents](#use-it-from-other-agents-mcp).

### What agent does openSkydive use?

openJiuwen computer-use. It reads each app's accessibility tree as well as screenshots, and it is made for
long tasks across several apps. openSkydive adds the overlay, installers for all three systems, an MCP server,
Private mode for one app, and Dry run and Guide modes. See [Acknowledgements](#acknowledgements).

### Is openSkydive affiliated with OpenAI?

No. openSkydive is an independent project by [ThinkFlow Lab](https://thinkflowlab.ai/).

## Build the installers

```bash
scripts/build-dmg.sh        # macOS: openSkydive.app and a disk image
scripts/build-linux.sh      # Linux: a .deb package
```

On Windows, in PowerShell: `scripts\build-exe.ps1`. Each build includes the agent. GitHub builds all three
every night from `main`. A `v*` tag creates a draft release with the installers and `SHA256SUMS`, and a
maintainer publishes it from the Releases page.
[Options, signing and what each package needs](docs/building.md)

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
  version = {0.2.0},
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
