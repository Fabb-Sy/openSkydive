# openSkydive Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Tauri 2 desktop app (macOS, Windows) whose glass overlay drives and reports on an openJiuwen computer-use agent.

**Architecture:** Three processes' worth of code behind one JSON-lines protocol. The TypeScript overlay is a pure reducer (`event -> view state`) plus dumb DOM views. The Rust core owns OS concerns (hotkeys, windows, settings, child process) behind traits. The Python bridge adapts computer-use's agent to the protocol and enforces modes and confirmation.

**Tech Stack:** Tauri 2, Rust (serde, thiserror), TypeScript (Vite, Vitest, jsdom), Python 3.12 (pytest, uv), openJiuwen computer-use.

**Spec:** `docs/plan.md`

## Global Constraints

- One protocol, defined once in `protocol/fixtures.jsonl`; every language has a contract test that parses every fixture line.
- Dependencies point inward: `core` imports nothing from `ui`, `transport` or Tauri. OS and network sit behind interfaces (`AgentTransport`, `SettingsStore`, `Clock`, `AgentBackend`).
- No production code without a failing test first. Thin wiring files (`main.ts`, `lib.rs` Tauri setup, `__main__.py`) hold no logic and are covered by the end-to-end fake run.
- Keys are read from the environment or OS keychain, never written to the repo or logs.
- UI copy, colours and states follow the mock: blue acting, amber your move, green done, red stop or failure.
- Shortcuts: Mac `Alt+Space`, Windows `Ctrl+Shift+Space`; letters `Ctrl+Alt+<k>` on Mac, `Alt+Shift+<k>` on Windows.

## Review Focus

- A malformed or unknown line from the bridge must not crash the overlay; it is dropped and logged.
- The bridge process dying mid-task must surface as `failed`, not a stuck Working pill.
- Stop during Thinking (before any step) must return to idle and ignore late events from the cancelled task.
- A settings file from an older version, or a corrupt one, must load as defaults without losing the app.
- Two shortcuts bound to the same keys must be refused before saving.

## File Structure

```
protocol/fixtures.jsonl          one example of every event and command
src/core/protocol.ts             types + parseEvent(line)
src/core/overlayState.ts         reduce(state, event|uiAction) -> state
src/core/format.ts               elapsed(), stepMeta()
src/core/modelRef.ts             parse/format "provider/model"
src/core/shortcuts.ts            defaults per platform, conflict check
src/transport/transport.ts       AgentTransport interface
src/transport/fakeTransport.ts   scripted agent for demo and tests
src/transport/tauriTransport.ts  thin: invoke + listen
src/ui/view.ts                   render(state) -> DOM (pill, bar, ring, guide ink)
src/ui/controller.ts             transport + reducer + view + ticker
src/main.ts, index.html, styles/glass.css
src-tauri/src/protocol.rs        serde mirror of the protocol
src-tauri/src/esc_esc.rs         double-press detector with injected time
src-tauri/src/model_ref.rs       provider/model
src-tauri/src/settings.rs        Settings + SettingsStore trait + file store
src-tauri/src/shortcuts.rs       action table, validation
src-tauri/src/backend.rs         AgentBackend trait, ProcessBackend, line pump
src-tauri/src/lib.rs             Tauri wiring only
bridge/openskydive_bridge/protocol.py   dataclasses <-> JSON
bridge/openskydive_bridge/mapping.py    computer-use events -> protocol events
bridge/openskydive_bridge/gate.py       mode and confirmation policy
bridge/openskydive_bridge/session.py    command loop over an injected agent
bridge/openskydive_bridge/fake_agent.py scripted agent
bridge/openskydive_bridge/real_agent.py computer-use adapter (thin)
bridge/openskydive_bridge/mcp_server.py MCP tools over the same session
bridge/openskydive_bridge/__main__.py   stdin/stdout wiring
```

## Tasks

Each task follows red, green, refactor. "Test" names the first failing test.

### M1 Overlay shell

- [ ] **1.1 Protocol contract (TS).** `parseEvent(line): AgentEvent | null`. Test: every `fixtures.jsonl` event line parses to its `type`; garbage returns `null`.
- [ ] **1.2 Reducer.** `reduce(state, input)`; phases `idle|prompt|thinking|working|guiding|paused|confirm|undone|done|failed`. Tests: one per transition in the spec, plus "late events after stop are ignored" using a task id.
- [ ] **1.3 Format.** `elapsed(ms) -> "0:07"`, `stepMeta`. 
- [ ] **1.4 Fake transport.** Scripted events on a fake timer; `stop` halts the script.
- [ ] **1.5 View.** `render(state, root)`: pill text, buttons, ring colour, guide ink, dry-run tag. Tests assert DOM text, roles and `data-phase`.
- [ ] **1.6 Controller.** Wires transport to reducer to view; UI clicks become commands.
- [ ] **1.7 Tauri window.** Transparent, always-on-top, no decorations, click-through outside controls; global hotkey toggles the bar; tray/menu-bar item. Verified by running the app.
- [ ] **1.8 Esc twice (Rust).** `EscEsc::press(now) -> bool`, true on the second press within 1000 ms.

### M2 Setup and model settings

- [ ] **2.1 `ModelRef` (TS + Rust).** `parse("openrouter/anthropic/claude-haiku-5.5")` -> provider `openrouter`, model `anthropic/claude-haiku-5.5`; rejects empty parts and unknown providers.
- [ ] **2.2 Settings store (Rust).** `Settings::default()`, `FileStore::load/save`; corrupt or older file loads defaults.
- [ ] **2.3 Setup checks.** `SetupCheck` trait per item (accessibility, screen recording, driver, key); view lists results.
- [ ] **2.4 Settings window.** Models pane bound to the store.

### M3 Bridge and real agent

- [ ] **3.1 Protocol (Python).** Contract test over the same fixtures.
- [ ] **3.2 Mapping.** computer-use `tool_call{title}` -> `step`; `desktop_paused` -> `paused`; `tool_error` -> `failed`; final answer -> `done`.
- [ ] **3.3 Session.** `start`, `follow_up`, `stop` over an injected agent; stop cancels and emits nothing further for that task id.
- [ ] **3.4 Backend (Rust).** `ProcessBackend` spawns the bridge, pumps lines, reports exit as `failed`.
- [ ] **3.5 Real agent adapter.** `create_agent` with provider/base URL/model from settings. Verified by a live run (needs the key and OS permissions).

### M4 Control

- [ ] **4.1 Confirmation policy.** `needs_confirmation(title, code) -> bool` for send, delete, pay, password. `Gate.check` suspends the call until `answer`.
- [ ] **4.2 Pause rule.** Pause only when the frontmost window is the agent's target.
- [ ] **4.3 Wire Stop, Esc twice, Pause/Resume, Allow/Skip.**

### M5 Dry run and Guide

- [ ] **5.1 Gate modes.** Dry run and Guide refuse input intents; dry run emits `step{dry:true}`.
- [ ] **5.2 Guide tool.** `guide(point|circle|label)` -> `guide` events; view draws ink.

### M6 Shortcuts

- [ ] **6.1 Shortcut table.** Defaults per platform; `validate(bindings)` reports clashes.
- [ ] **6.2 Shortcuts pane.** Record new bindings.

### M7 Voice in

- [ ] **7.1 `SpeechSource` interface + mic toggle state in the reducer (`heard` events fill the bar).**
- [ ] **7.2 Engine.** Web Speech in the webview where available, else a local engine behind the same interface.

### M8 Appearance styles

- [ ] **8.1 `appearance: pill|popover|mascot` in settings; three views over the same state.**
- [ ] **8.2 Mascot pose map: idle sitting, listening peek, working laptop, done happy, asleep sleepy.**

### M9 MCP server

- [ ] **9.1 Tools `run_task`, `task_status`, `stop`, `set_mode`, `guide_point`, `observe` over `Session`; off unless enabled.**

### M10 Privacy and packaging

- [ ] **10.1 Capture scope setting passed to the agent; overlay excluded from capture.**
- [ ] **10.2 Bundles for macOS and Windows.**
