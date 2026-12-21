//! The bar's listener on Windows: Whisper on this computer, run by the bridge's own Python.
//!
//! Listening starts `python -m openskydive_bridge.dictation` from the bridge folder; it opens the microphone, finds
//! each sentence and writes one JSON line per sentence (see `bridge/openskydive_bridge/dictation.py`). Stopping
//! closes its input and ends it, so the microphone is released at once; if the app goes away, the closed input ends
//! it too. No audio or text leaves the computer.

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::Value;

use super::{Events, Heard, Status, StopKind, Stopped, VoiceEvent};
use crate::backend::python;

/// Names the folder with the Whisper model files; else `models/whisper` in the bridge folder.
pub const MODEL_VARIABLE: &str = "OPENSKYDIVE_WHISPER_DIR";
pub const NO_MODEL: &str =
    "Voice needs a Whisper model on this computer: see docs/local-voice.md. You can type instead.";
pub const NO_PYTHON: &str = "Voice needs the bridge's Python, which was not found. You can type instead.";

/// The model folder: the variable when it names a folder, else the bridge's own `models/whisper`.
pub fn model_dir(bridge_dir: &Path, named: Option<&str>) -> Option<PathBuf> {
    let folder = match named.map(str::trim).filter(|name| !name.is_empty()) {
        Some(name) => PathBuf::from(name),
        None => bridge_dir.join("models").join("whisper"),
    };
    folder.is_dir().then_some(folder)
}

/// One line from the dictation process.
#[derive(Debug, PartialEq)]
pub enum Line {
    Ready,
    Text(Heard),
    Ended(Stopped),
}

pub fn parse_line(line: &str) -> Option<Line> {
    let value: Value = serde_json::from_str(line).ok()?;
    if let Some(reason) = value["ended"].as_str() {
        let kind = if value["kind"] == "lasting" { StopKind::Lasting } else { StopKind::Passing };
        return Some(Line::Ended(Stopped { reason: reason.to_string(), kind }));
    }
    if let Some(text) = value["text"].as_str() {
        let text = text.trim();
        return (!text.is_empty()).then(|| {
            Line::Text(Heard { text: text.to_string(), is_final: value["final"].as_bool().unwrap_or(true) })
        });
    }
    (value["ready"] == true).then_some(Line::Ready)
}

struct Active {
    child: Child,
    input: Option<ChildStdin>,
}

#[derive(Default)]
pub struct LocalVoice {
    active: Arc<Mutex<Option<Active>>>,
    /// Bumped by every start and stop, so lines from a listener that was stopped are not passed on.
    turn: Arc<AtomicU64>,
}

impl LocalVoice {
    pub fn status(&self, bridge_dir: &Path) -> Status {
        if !python(bridge_dir, cfg!(windows)).program.is_file() {
            return Status::unavailable(NO_PYTHON);
        }
        match model_dir(bridge_dir, std::env::var(MODEL_VARIABLE).ok().as_deref()) {
            Some(_) => Status::available(),
            None => Status::unavailable(NO_MODEL),
        }
    }

    pub fn start(&self, bridge_dir: &Path, locale: &str, events: Events) -> Result<(), String> {
        self.stop();
        let model = model_dir(bridge_dir, std::env::var(MODEL_VARIABLE).ok().as_deref()).ok_or(NO_MODEL)?;
        let python = python(bridge_dir, cfg!(windows));
        let mut command = Command::new(&python.program);
        command
            .args(python.flags)
            .args(["-m", "openskydive_bridge.dictation", "--locale", locale])
            .current_dir(bridge_dir)
            .env(MODEL_VARIABLE, &model)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(crate::backend::CREATE_NO_WINDOW);
        }
        let mut child = command.spawn().map_err(|error| format!("Voice could not start: {error}"))?;
        let (output, input) = (child.stdout.take(), child.stdin.take());
        let turn = self.turn.fetch_add(1, Ordering::SeqCst) + 1;
        *self.active.lock().unwrap() = Some(Active { child, input });
        let turns = self.turn.clone();
        std::thread::spawn(move || {
            let current = || turns.load(Ordering::SeqCst) == turn;
            let mut ended = false;
            for line in output.into_iter().flat_map(|out| BufReader::new(out).lines().map_while(Result::ok)) {
                if !current() {
                    return;
                }
                match parse_line(&line) {
                    Some(Line::Text(heard)) => events(VoiceEvent::Text(heard)),
                    Some(Line::Ended(stopped)) => {
                        ended = true;
                        events(VoiceEvent::Ended(stopped));
                    }
                    _ => {}
                }
            }
            if !ended && current() {
                events(VoiceEvent::Ended(Stopped::passing("Voice stopped")));
            }
        });
        Ok(())
    }

    pub fn stop(&self) {
        self.turn.fetch_add(1, Ordering::SeqCst);
        if let Some(mut active) = self.active.lock().unwrap().take() {
            drop(active.input.take());
            let _ = active.child.kill();
            let _ = active.child.wait();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_sentence_reaches_the_bar_as_final_text() {
        assert_eq!(
            parse_line(r#"{"text": " Buka Notepad ", "final": true}"#),
            Some(Line::Text(Heard { text: "Buka Notepad".into(), is_final: true }))
        );
        assert_eq!(parse_line(r#"{"text": "   ", "final": true}"#), None);
    }

    #[test]
    fn an_end_keeps_its_reason_and_kind_and_anything_else_is_ignored() {
        assert_eq!(
            parse_line(r#"{"ended": "No microphone could be opened.", "kind": "passing"}"#),
            Some(Line::Ended(Stopped { reason: "No microphone could be opened.".into(), kind: StopKind::Passing }))
        );
        let lasting = parse_line(r#"{"ended": "no model", "kind": "lasting"}"#);
        assert!(matches!(lasting, Some(Line::Ended(Stopped { kind: StopKind::Lasting, .. }))));
        assert_eq!(parse_line(r#"{"ready": true}"#), Some(Line::Ready));
        assert_eq!(parse_line("Traceback (most recent call last):"), None);
    }

    #[test]
    fn the_model_folder_is_the_named_one_or_the_bridges_own() {
        let dir = tempfile::tempdir().unwrap();
        let bridge = dir.path().join("bridge");
        let named = dir.path().join("whisper-small");
        std::fs::create_dir_all(&named).unwrap();
        assert_eq!(model_dir(&bridge, Some(named.to_str().unwrap())), Some(named.clone()));
        assert_eq!(model_dir(&bridge, None), None);
        assert_eq!(model_dir(&bridge, Some("  ")), None);
        std::fs::create_dir_all(bridge.join("models").join("whisper")).unwrap();
        assert_eq!(model_dir(&bridge, Some(" ")), Some(bridge.join("models").join("whisper")));
        assert_eq!(model_dir(&bridge, Some(dir.path().join("missing").to_str().unwrap())), None);
    }
}
