//! Cloud voice audio never travels through a webview or a remote client.
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex};

use super::frames::{Frame, FrameSink};
use base64::{engine::general_purpose::STANDARD, Engine};

pub(crate) type SendLine = Arc<dyn Fn(&str) + Send + Sync>;
const FAILED: &str = r#"{"dir":"command","type":"voice_device_failed"}"#;

#[derive(Default)]
pub(crate) struct Duplex {
    #[cfg(test)]
    test_device: Mutex<Option<Device>>,
    requested: AtomicBool,
    active: Mutex<Option<Stream>>,
}

struct Stream {
    stopped: Arc<AtomicBool>,
    generation: Arc<AtomicU64>,
    speaker: mpsc::SyncSender<(u64, Vec<u8>)>,
}

impl Drop for Stream {
    fn drop(&mut self) {
        self.stopped.store(true, Ordering::Release);
    }
}

fn encode(frame: &Frame) -> String {
    let bytes: Vec<_> = frame
        .samples
        .iter()
        .flat_map(|x| ((*x * 32768.0) as i16).to_le_bytes())
        .collect();
    format!(
        r#"{{"dir":"command","type":"voice_pcm","pcm":"{}"}}"#,
        STANDARD.encode(bytes)
    )
}

impl Duplex {
    pub fn request(&self) {
        self.requested.store(true, Ordering::Release);
    }

    pub fn stop(&self) -> bool {
        let pending = self.requested.swap(false, Ordering::AcqRel);
        self.stop_device() || pending
    }

    pub fn stop_device(&self) -> bool {
        self.active.lock().unwrap().take().is_some()
    }

    fn cut(&self) {
        if let Some(stream) = self.active.lock().unwrap().as_ref() {
            stream.generation.fetch_add(1, Ordering::AcqRel);
        }
    }

    pub fn receive(&self, line: &str, send: SendLine) -> bool {
        if !line.contains("voice_") && !line.contains("live_voice") && self.active.lock().unwrap().is_none() {
            return false;
        }
        let Ok(value) = serde_json::from_str::<serde_json::Value>(line) else {
            return false;
        };
        match value["type"].as_str() {
            Some("live_voice") => {
                let mut active = self.active.lock().unwrap();
                if value["on"] != true {
                    active.take();
                    if !value["reason"].as_str().unwrap_or_default().is_empty() {
                        self.requested.store(false, Ordering::Release);
                    }
                }
                false
            }
            Some("voice_ready") => {
                let mut active = self.active.lock().unwrap();
                if active.is_none() && self.requested.swap(false, Ordering::AcqRel) {
                    #[cfg(test)]
                    let device = self.test_device.lock().unwrap().unwrap_or(unavailable);
                    #[cfg(all(not(test), target_os = "macos"))]
                    let device = super::macos::duplex;
                    #[cfg(all(not(test), not(target_os = "macos")))]
                    let device = unavailable;
                    *active = Some(Stream::start(send, device));
                }
                true
            }
            Some("stopped" | "failed" | "done") => {
                self.cut();
                false
            }
            Some("voice_cut") => {
                self.cut();
                true
            }
            Some("voice_audio") => {
                if let Some(stream) = self.active.lock().unwrap().as_ref() {
                    let seq = stream.generation.load(Ordering::Acquire);
                    if let Some(data) = value["pcm"].as_str().filter(|s| s.len() <= 12800) {
                        if let Ok(bytes) = STANDARD.decode(data) {
                            if !bytes.is_empty() && bytes.len() % 2 == 0 {
                                let _ = stream.speaker.try_send((seq, bytes));
                            }
                        }
                    }
                }
                true
            }
            _ => false,
        }
    }
}

type Output = mpsc::Receiver<(u64, Vec<u8>)>;
type Device = fn(FrameSink, Output, &AtomicU64, &AtomicBool, &AtomicBool) -> Result<(), String>;

#[cfg(any(test, not(target_os = "macos")))]
fn unavailable(_: FrameSink, _: Output, _: &AtomicU64, _: &AtomicBool, _: &AtomicBool) -> Result<(), String> {
    Err("Audio unavailable".into())
}

impl Stream {
    fn start(send: SendLine, device: Device) -> Self {
        let stopped = Arc::new(AtomicBool::new(false));
        let generation = Arc::new(AtomicU64::new(0));
        let (speaker, rx) = mpsc::sync_channel(32);
        let stream = Self {
            stopped: stopped.clone(),
            generation: generation.clone(),
            speaker,
        };
        std::thread::spawn(move || {
            // Neither the real-time tap nor the playback loop can block on bridge stdin.
            let (tx, frames) = mpsc::sync_channel::<Frame>(25);
            let overflow = Arc::new(AtomicBool::new(false));
            let full = overflow.clone();
            let sink: FrameSink = Arc::new(move |frame| {
                if tx.try_send(frame.clone()).is_err() {
                    full.store(true, Ordering::Release);
                }
            });
            let done = stopped.clone();
            let writer = send.clone();
            std::thread::spawn(move || {
                while let Ok(frame) = frames.recv() {
                    if done.load(Ordering::Acquire) {
                        break;
                    }
                    writer(&encode(&frame));
                }
            });
            let failed = device(sink, rx, &generation, &stopped, &overflow).is_err();
            if failed && !stopped.swap(true, Ordering::AcqRel) {
                send(FAILED);
            }
        });
        stream
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    const ON: &str = r#"{"dir":"event","type":"voice_ready"}"#;
    const OFF: &str = r#"{"dir":"event","type":"live_voice","on":false}"#;
    const AUDIO: &str = r#"{"dir":"event","type":"voice_audio","pcm":"AQA="}"#;

    #[test]
    fn permission_failure_requires_a_fresh_request_and_never_opens_a_real_device() {
        let device = Duplex::default();
        let (tx, rx) = mpsc::channel();
        let send: SendLine = Arc::new(move |line| tx.send(line.to_owned()).unwrap());
        device.receive(ON, send.clone());
        assert!(device.active.lock().unwrap().is_none());
        for _ in 0..2 {
            device.request();
            device.receive(ON, send.clone());
            assert_eq!(rx.recv_timeout(Duration::from_secs(2)).unwrap(), FAILED);
            device.receive(OFF, send.clone());
            assert!(device.receive(AUDIO, send.clone()));
            assert!(device.active.lock().unwrap().is_none());
        }
    }

    #[test]
    fn closing_before_ready_revokes_even_a_late_permission_request() {
        let device = Duplex::default();
        device.request();
        assert!(device.stop());
        assert!(device.receive(ON, Arc::new(|_| panic!("revoked"))));
        assert!(device.active.lock().unwrap().is_none());
    }

    #[test]
    fn audio_stays_native_and_cut_invalidates_queued_samples() {
        let device = Duplex::default();
        let (speaker, rx) = mpsc::sync_channel(2);
        let generation = Arc::new(AtomicU64::new(0));
        let stopped = Arc::new(AtomicBool::new(false));
        *device.active.lock().unwrap() = Some(Stream {
            speaker,
            generation: generation.clone(),
            stopped: stopped.clone(),
        });
        let send: SendLine = Arc::new(|_| panic!("unexpected input"));
        assert!(device.receive(AUDIO, send.clone()));
        assert!(device.receive(r#"{"type":"voice_cut"}"#, send.clone()));
        let (seq, data) = rx.try_recv().unwrap();
        assert_ne!(seq, generation.load(Ordering::Acquire));
        assert_eq!(data, [1, 0]);
        device.stop();
        assert!(stopped.load(Ordering::Acquire));
        assert!(device.receive(AUDIO, send));
        assert!(rx.try_recv().is_err());
    }

    #[cfg(target_os = "macos")]
    mod replay {
        include!(concat!(env!("CARGO_MANIFEST_DIR"), "/../qa/replay/duplex_native.rs"));
    }
}
