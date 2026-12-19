//! Owns the bridge process: starts it on the first command, restarts it after it dies,
//! and reports a task the dead process left unfinished.

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use crate::backend::{AgentBackend, Invocation, ProcessBackend};
use crate::tracker::TaskTracker;

pub type Sink = Arc<dyn Fn(String) + Send + Sync>;
const VOICE_LOST: &str = r#"{"dir":"event","type":"live_voice","on":false,"connected":false,"spent_usd":0.0,"reason":"Voice stopped with the agent. Turn Cloud voice on again."}"#;
pub type ExitHook = Arc<dyn Fn() + Send + Sync>;

struct Running {
    backend: ProcessBackend,
    alive: Arc<AtomicBool>,
}

pub struct Agent {
    invocation: Box<dyn Fn() -> Invocation + Send + Sync>,
    sink: Sink,
    tracker: Arc<Mutex<TaskTracker>>,
    running: Arc<Mutex<Option<Running>>>,
    pub(crate) duplex: Arc<crate::voice::duplex::Duplex>,
    /// Which bridge process is the current one; lines and exits from a replaced one are ignored.
    generation: Arc<AtomicU64>,
    /// Set when the bridge must be replaced once the task it is running is over.
    stale: AtomicBool,
    /// Called when the current bridge process exits or its output closes, after any failure it left is sent.
    exit_hook: Arc<Mutex<Option<ExitHook>>>,
}

impl Agent {
    pub fn new(invocation: impl Fn() -> Invocation + Send + Sync + 'static, sink: Sink) -> Self {
        Self {
            invocation: Box::new(invocation),
            sink,
            tracker: Arc::new(Mutex::new(TaskTracker::default())),
            running: Arc::default(),
            duplex: Arc::default(),
            generation: Arc::new(AtomicU64::new(0)),
            stale: AtomicBool::new(false),
            exit_hook: Arc::new(Mutex::new(None)),
        }
    }

    /// Calls `hook` each time the current bridge process exits or closes its output.
    pub fn on_exit(&self, hook: ExitHook) {
        *self.exit_hook.lock().unwrap() = Some(hook);
    }

    pub fn send(&self, line: &str) {
        if !self.is_busy() && self.stale.swap(false, Ordering::SeqCst) {
            let opening = serde_json::from_str::<serde_json::Value>(line)
                .is_ok_and(|v| v["type"] == "set_live_voice" && v["on"] == true);
            self.replace(opening);
        }
        self.tracker.lock().unwrap().sent(line);
        let mut running = self.running.lock().unwrap();
        if !running.as_ref().is_some_and(|r| r.alive.load(Ordering::SeqCst)) {
            *running = None;
            match self.spawn() {
                Ok(started) => *running = Some(started),
                Err(error) => return self.fail(&format!("Couldn't start the agent: {error}")),
            }
        }
        if let Some(started) = running.as_mut() {
            if let Err(error) = started.backend.send(line) {
                drop(running);
                self.fail(&format!("Couldn't reach the agent: {error}"));
            }
        }
    }

    /// Gives a line to the bridge that runs now, if one does; starts none. For news the core alone has, such as
    /// Private mode being chosen while a task keeps the old bridge.
    pub fn tell_if_running(&self, line: &str) {
        let mut running = self.running.lock().unwrap();
        if let Some(started) = running.as_mut().filter(|r| r.alive.load(Ordering::SeqCst)) {
            let _ = started.backend.send(line);
        }
    }

    /// True while a task the bridge was given has not ended.
    pub fn is_busy(&self) -> bool {
        self.tracker.lock().unwrap().is_busy()
    }

    /// Ends the bridge so that the next task uses new settings, for example a new model.
    /// A task that is running is left to finish on the bridge it started on.
    pub fn restart(&self) {
        if self.is_busy() {
            self.stale.store(true, Ordering::SeqCst);
        } else {
            self.replace(false);
        }
    }

    fn replace(&self, opening: bool) {
        self.generation.fetch_add(1, Ordering::SeqCst);
        // Keep a pending click for the new process. Never re-arm a request revoked by close or Private.
        let lost = if opening { self.duplex.stop_device() } else { self.duplex.stop() };
        if lost {
            (self.sink)(VOICE_LOST.to_owned());
        }
        self.stale.store(false, Ordering::SeqCst);
        *self.running.lock().unwrap() = None;
    }

    fn fail(&self, reason: &str) {
        if let Some(event) = self.tracker.lock().unwrap().failure(reason) {
            (self.sink)(event);
        }
    }

    fn spawn(&self) -> std::io::Result<Running> {
        let alive = Arc::new(AtomicBool::new(true));
        let mine = self.generation.fetch_add(1, Ordering::SeqCst) + 1;
        let current = self.generation.clone();
        let (sink, tracker) = (self.sink.clone(), self.tracker.clone());
        let running = Arc::downgrade(&self.running);
        let generation = current.clone();
        let write: crate::voice::duplex::SendLine = Arc::new(move |line| {
            if let Some(running) = running.upgrade() {
                let mut slot = running.lock().unwrap();
                if generation.load(Ordering::Acquire) == mine {
                    if let Some(child) = slot.as_mut().filter(|r| r.alive.load(Ordering::Acquire)) {
                        let _ = child.backend.send(line);
                    }
                }
            }
        });
        let duplex = self.duplex.clone();
        let on_line = move |line: String| {
            if current.load(Ordering::SeqCst) == mine {
                if duplex.receive(&line, write.clone()) {
                    return;
                }
                tracker.lock().unwrap().received(&line);
                sink(line);
            }
        };
        let (sink, tracker, flag) = (self.sink.clone(), self.tracker.clone(), alive.clone());
        let current = self.generation.clone();
        let hook = self.exit_hook.clone();
        let duplex = self.duplex.clone();
        let on_exit = move || {
            flag.store(false, Ordering::SeqCst);
            if current.load(Ordering::SeqCst) != mine {
                return;
            }
            if duplex.stop() {
                sink(VOICE_LOST.to_owned());
            }
            let failure = tracker.lock().unwrap().failure("The agent stopped unexpectedly");
            if let Some(event) = failure {
                sink(event);
            }
            let hook = hook.lock().unwrap().clone();
            if let Some(hook) = hook {
                hook();
            }
        };
        let backend = ProcessBackend::spawn(&(self.invocation)(), on_line, on_exit)?;
        Ok(Running { backend, alive })
    }
}

/// Where the bridge lives: in the app's resources when the installer bundled a runtime there,
/// else next to the sources this app was built from.
pub fn bridge_dir(resources: Option<PathBuf>) -> PathBuf {
    if let Ok(dir) = std::env::var("OPENSKYDIVE_BRIDGE_DIR") {
        return PathBuf::from(dir);
    }
    let bundled = resources.map(|dir| without_verbatim_prefix(dir).join("bridge"));
    match bundled {
        Some(dir) if dir.join("runtime").is_dir() => dir,
        _ => PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("bridge"),
    }
}

/// The path without Windows' `\\?\` prefix, which the app's resource folder comes with (Tauri canonicalizes the
/// executable's path). Every program the bridge starts inherits that prefix through the runtime's own path, and the
/// computer-use driver, a .NET Framework program, cannot start from such a path ("Illegal characters in path"). Kept
/// when the plain form would not be a path Windows reads as the same file: not a drive or a share, or MAX_PATH or
/// longer.
fn without_verbatim_prefix(path: PathBuf) -> PathBuf {
    const MAX_PATH: usize = 260;
    let Some(text) = path.to_str() else { return path };
    let plain = match text.strip_prefix(r"\\?\") {
        Some(rest) if matches!(rest.as_bytes(), [drive, b':', b'\\', ..] if drive.is_ascii_alphabetic()) => {
            rest.to_string()
        }
        // The first four bytes are ASCII, so `rest[4..]` starts on a character.
        Some(rest) if rest.len() > 4 && rest.as_bytes()[..4].eq_ignore_ascii_case(b"UNC\\") => {
            format!(r"\\{}", &rest[4..])
        }
        _ => return path,
    };
    if plain.len() >= MAX_PATH {
        return path;
    }
    PathBuf::from(plain)
}

#[cfg(test)]
mod bridge_dir_tests {
    use super::*;

    fn checkout_bridge() -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("bridge")
    }

    #[test]
    fn an_app_with_a_bundled_runtime_uses_it_even_beside_a_checkout() {
        let resources = tempfile::tempdir().unwrap();
        std::fs::create_dir_all(resources.path().join("bridge").join("runtime")).unwrap();
        assert_eq!(
            bridge_dir(Some(resources.path().to_path_buf())),
            resources.path().join("bridge")
        );
    }

    #[test]
    fn the_resource_folder_loses_the_verbatim_prefix_the_driver_cannot_start_from() {
        let plain = |text: &str| without_verbatim_prefix(PathBuf::from(text));
        assert_eq!(
            plain(r"\\?\C:\Users\me\AppData\Local\openSkydive"),
            PathBuf::from(r"C:\Users\me\AppData\Local\openSkydive")
        );
        assert_eq!(
            plain(r"\\?\UNC\server\share\openSkydive"),
            PathBuf::from(r"\\server\share\openSkydive")
        );
        // Paths without the prefix, and prefixed ones with no plain equivalent, stay as they are.
        for kept in [
            r"C:\Program Files\openSkydive",
            "/Applications/openSkydive.app/Contents/Resources",
            r"\\?\Volume{0b1c2d3e-0000-0000-0000-100000000000}\openSkydive",
        ] {
            assert_eq!(plain(kept), PathBuf::from(kept));
        }
        let long = format!(r"\\?\C:\{}", "a".repeat(260));
        assert_eq!(plain(&long), PathBuf::from(&long));
    }

    #[cfg(windows)]
    #[test]
    fn a_canonicalized_resource_folder_gives_a_bridge_without_the_prefix() {
        let resources = tempfile::tempdir().unwrap();
        std::fs::create_dir_all(resources.path().join("bridge").join("runtime")).unwrap();
        let canonical = std::fs::canonicalize(resources.path()).unwrap();
        assert!(canonical.to_str().unwrap().starts_with(r"\\?\"));
        assert!(!bridge_dir(Some(canonical)).to_str().unwrap().starts_with(r"\\?\"));
    }

    #[test]
    fn an_app_without_a_bundled_runtime_uses_the_checkout() {
        let resources = tempfile::tempdir().unwrap();
        assert_eq!(bridge_dir(Some(resources.path().to_path_buf())), checkout_bridge());
        assert_eq!(bridge_dir(None), checkout_bridge());
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::sync::mpsc;
    use std::time::Duration;

    const START: &str = r#"{"dir":"command","type":"start","task":"t1","text":"x","mode":"act"}"#;
    const WAIT: Duration = Duration::from_secs(5);

    fn shell(script: &'static str) -> impl Fn() -> Invocation + Send + Sync {
        move || Invocation {
            program: "/bin/sh".into(),
            args: vec!["-c".into(), script.into()],
            cwd: "/".into(),
            env: vec![],
        }
    }

    fn agent(script: &'static str) -> (Agent, mpsc::Receiver<String>) {
        let (tx, rx) = mpsc::channel();
        let tx = Mutex::new(tx);
        (
            Agent::new(
                shell(script),
                Arc::new(move |line| tx.lock().unwrap().send(line).unwrap()),
            ),
            rx,
        )
    }

    #[test]
    fn passes_lines_both_ways() {
        let (agent, rx) = agent("read line; echo \"$line\"; sleep 5");
        agent.send(START);
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), START);
    }

    #[test]
    fn replacing_a_stale_bridge_keeps_only_the_new_request_for_the_microphone() {
        let (agent, rx) = agent(r#"read line; echo '{"dir":"event","type":"voice_ready"}'; read line; echo "$line"; sleep 1"#);
        agent.stale.store(true, Ordering::SeqCst);
        agent.duplex.request();
        agent.send(r#"{"dir":"command","type":"set_live_voice","on":true}"#);
        // No real device in tests: the new request got as far as the permission check.
        let line = rx.recv_timeout(WAIT).unwrap();
        assert!(line.contains("voice_device_failed"), "{line}");
    }

    #[test]
    fn a_bridge_that_dies_mid_task_is_reported_as_a_failure() {
        let (agent, rx) = agent("read line; exit 1");
        agent.send(START);
        let event: serde_json::Value = serde_json::from_str(&rx.recv_timeout(WAIT).unwrap()).unwrap();
        assert_eq!(
            (event["type"].as_str(), event["task"].as_str()),
            (Some("failed"), Some("t1"))
        );
        assert_eq!(event["reason"], "The agent stopped unexpectedly");
    }

    #[test]
    fn the_exit_hook_runs_when_the_bridge_exits_even_with_no_task_running() {
        let (agent, _rx) = agent("read line; exit 0");
        let (tx, exits) = mpsc::channel();
        let tx = Mutex::new(tx);
        agent.on_exit(Arc::new(move || tx.lock().unwrap().send(()).unwrap()));
        agent.send(r#"{"dir":"command","type":"set_mode","mode":"act"}"#);
        exits.recv_timeout(WAIT).unwrap();
    }

    #[test]
    fn a_bridge_that_cannot_start_is_reported_as_a_failure() {
        let (tx, rx) = mpsc::channel();
        let tx = Mutex::new(tx);
        let missing = || Invocation {
            program: "/no/such/python".into(),
            args: vec![],
            cwd: "/".into(),
            env: vec![],
        };
        let agent = Agent::new(missing, Arc::new(move |line| tx.lock().unwrap().send(line).unwrap()));
        agent.send(START);
        let event: serde_json::Value = serde_json::from_str(&rx.recv_timeout(WAIT).unwrap()).unwrap();
        assert!(event["reason"]
            .as_str()
            .unwrap()
            .starts_with("Couldn't start the agent"));
    }

    const DONE: &str = r#"{"dir":"event","type":"done","task":"t1","summary":"","steps":0}"#;

    #[test]
    fn a_replaced_bridge_ending_late_does_not_fail_the_new_task() {
        // The shell's own child keeps the old output open after the shell is killed.
        let (agent, rx) = agent(
            "read line; echo \"$line\"; echo '{\"dir\":\"event\",\"type\":\"done\",\"task\":\"t1\",\"summary\":\"\",\"steps\":0}'; sleep 4",
        );
        agent.send(START);
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), START);
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), DONE);
        agent.restart();
        let next = START.replace("t1", "t2");
        agent.send(&next);
        let deadline = std::time::Instant::now() + Duration::from_millis(1500);
        while let Some(left) = deadline.checked_duration_since(std::time::Instant::now()) {
            match rx.recv_timeout(left) {
                Ok(line) => assert!(!(line.contains("failed") && line.contains("t2")), "{line}"),
                Err(_) => break,
            }
        }
    }

    /// Prints its process id, then echoes every line it is sent.
    const ECHO: &str = "echo \"pid $$\"; while read line; do echo \"$line\"; done";

    #[test]
    fn a_restart_during_a_task_leaves_the_task_running() {
        let (agent, rx) = agent(ECHO);
        agent.send(START);
        let first = rx.recv_timeout(WAIT).unwrap();
        assert!(first.starts_with("pid "), "{first}");
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), START);
        agent.restart();
        let pause = r#"{"dir":"command","type":"pause","task":"t1"}"#;
        agent.send(pause);
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), pause, "the running bridge was replaced");
        assert!(agent.is_busy());
    }

    #[test]
    fn a_restart_during_a_task_takes_effect_once_the_task_is_over() {
        let (agent, rx) = agent(ECHO);
        agent.send(START);
        let first = rx.recv_timeout(WAIT).unwrap();
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), START);
        agent.restart();
        // The echo bridge ends the task by sending the ending back.
        agent.send(DONE);
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), DONE);
        assert!(!agent.is_busy());
        let next = START.replace("t1", "t2");
        agent.send(&next);
        let second = rx.recv_timeout(WAIT).unwrap();
        assert!(second.starts_with("pid ") && second != first, "{first} then {second}");
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), next);
    }

    #[test]
    fn a_restart_when_idle_replaces_the_bridge_at_once() {
        let (agent, rx) = agent(ECHO);
        let line = r#"{"dir":"command","type":"set_mode","mode":"dry"}"#;
        agent.send(line);
        let first = rx.recv_timeout(WAIT).unwrap();
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), line);
        agent.restart();
        agent.send(line);
        let second = rx.recv_timeout(WAIT).unwrap();
        assert!(second.starts_with("pid ") && second != first, "{first} then {second}");
    }

    #[test]
    fn a_dead_bridge_is_started_again_for_the_next_command() {
        let (agent, rx) = agent("read line; echo \"$line\"; exit 0");
        agent.send(START);
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), START);
        let _failure = rx.recv_timeout(WAIT).unwrap();
        std::thread::sleep(Duration::from_millis(100));
        let again = START.replace("t1", "t2");
        agent.send(&again);
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), again);
    }
}
