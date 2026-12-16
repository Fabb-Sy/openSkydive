//! Lets other agents (through the MCP server) start and watch tasks in the running app.
//! Listens on 127.0.0.1 only, and only clients that know the token written to a private file may talk.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use serde_json::Value;

/// What a client asked for, after checking it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RemoteAction {
    RunTask {
        text: String,
        mode: String,
    },
    /// The calling agent will drive the task itself, one step at a time.
    Begin {
        text: String,
        mode: String,
    },
    Step {
        task: String,
        id: String,
        title: String,
        code: String,
    },
    Finish {
        task: String,
        summary: String,
    },
    Stop,
    SetMode(String),
}

impl RemoteAction {
    /// Whether this asks the overlay to start a task; its sender waits to hear the task's id.
    pub fn starts_task(&self) -> bool {
        matches!(self, RemoteAction::RunTask { .. } | RemoteAction::Begin { .. })
    }

    /// The request for the overlay, for the actions that go through it.
    pub fn overlay_request(&self) -> Option<Value> {
        let request = match self {
            RemoteAction::RunTask { text, mode } => {
                serde_json::json!({ "type": "run_task", "text": text, "mode": mode })
            }
            RemoteAction::Begin { text, mode } => serde_json::json!({ "type": "drive", "text": text, "mode": mode }),
            RemoteAction::Stop => serde_json::json!({ "type": "stop" }),
            RemoteAction::SetMode(mode) => serde_json::json!({ "type": "set_mode", "mode": mode }),
            RemoteAction::Step { .. } | RemoteAction::Finish { .. } => return None,
        };
        Some(request)
    }

    /// The command line for the bridge, for the actions that go to it without the overlay.
    pub fn bridge_line(&self) -> Option<String> {
        let command = match self {
            RemoteAction::Step { task, id, title, code } => serde_json::json!({
                "dir": "command", "type": "step", "task": task, "id": id, "title": title, "code": code,
            }),
            RemoteAction::Finish { task, summary } => serde_json::json!({
                "dir": "command", "type": "finish", "task": task, "summary": summary,
            }),
            _ => return None,
        };
        Some(command.to_string())
    }
}

/// The id of a step's answer from the bridge, which goes to the one client that sent the step.
pub fn reply_id(line: &str) -> Option<String> {
    let value: Value = serde_json::from_str(line).ok()?;
    if value.get("dir")?.as_str()? != "reply" {
        return None;
    }
    value.get("id")?.as_str().map(str::to_string)
}

/// A bridge line as remote clients get it: a `confirm` loses its `preview` and `screen_text`, the picture of
/// the person's window and the text read from it, which only the overlay may show. A line that is not JSON
/// but names either is not sent at all (`None`): what it holds cannot be told apart. Every other line is
/// unchanged.
pub fn for_remote(line: &str) -> Option<std::borrow::Cow<'_, str>> {
    let Ok(parsed) = serde_json::from_str::<Value>(line) else {
        let names_the_window = line.contains("\"preview\"") || line.contains("\"screen_text\"");
        return (!names_the_window).then_some(line.into());
    };
    let Value::Object(mut event) = parsed else {
        return Some(line.into());
    };
    if event.get("type").and_then(Value::as_str) != Some("confirm") {
        return Some(line.into());
    }
    // What the question shows of the user's window: its picture and the text read from it.
    let picture = event.remove("preview").is_some();
    let words = event.remove("screen_text").is_some();
    if !picture && !words {
        return Some(line.into());
    }
    Some(Value::Object(event).to_string().into())
}

const MODES: [&str; 3] = ["act", "dry", "guide"];

pub fn parse_action(line: &str) -> Option<RemoteAction> {
    let value: Value = serde_json::from_str(line).ok()?;
    match value.get("type")?.as_str()? {
        "run_task" => task_request(&value).map(|(text, mode)| RemoteAction::RunTask { text, mode }),
        "begin" => task_request(&value).map(|(text, mode)| RemoteAction::Begin { text, mode }),
        "step" => step(&value),
        "finish" => finish(&value),
        "stop" => Some(RemoteAction::Stop),
        "set_mode" => Some(RemoteAction::SetMode(mode_of(&value, None)?)),
        _ => None,
    }
}

/// A known mode under "mode", or the default when there is none.
fn mode_of(value: &Value, default: Option<&str>) -> Option<String> {
    let mode = value.get("mode").and_then(Value::as_str).or(default)?;
    MODES.contains(&mode).then(|| mode.to_string())
}

/// A string under this key with something in it besides spaces.
fn filled(value: &Value, key: &str) -> Option<String> {
    let text = value.get(key)?.as_str()?.trim();
    (!text.is_empty()).then(|| text.to_string())
}

/// The text and mode of a task to start; the mode is act unless named.
fn task_request(value: &Value) -> Option<(String, String)> {
    Some((filled(value, "text")?, mode_of(value, Some("act"))?))
}

fn step(value: &Value) -> Option<RemoteAction> {
    Some(RemoteAction::Step {
        task: filled(value, "task")?,
        id: filled(value, "id")?,
        // The title may be blank: the overlay shows a plain word for it.
        title: value.get("title")?.as_str()?.to_string(),
        code: filled(value, "code")?,
    })
}

fn finish(value: &Value) -> Option<RemoteAction> {
    Some(RemoteAction::Finish {
        task: filled(value, "task")?,
        summary: value.get("summary")?.as_str()?.trim().to_string(),
    })
}

const NO_SHARED_APP: &str = "Private mode is on and no app is picked. Pick one in Settings → Privacy and safety.";

/// The reply that turns a task from another agent down before the overlay sees it; none when it may start.
pub fn rejection(busy: bool, shared_app: Option<&str>) -> Option<String> {
    let reason = match (shared_app, busy) {
        (Some(""), _) => NO_SHARED_APP,
        (_, true) => "busy",
        _ => return None,
    };
    Some(serde_json::json!({ "type": "rejected", "reason": reason }).to_string())
}

/// 32 random bytes as hex.
pub fn new_token() -> String {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).expect("the system has no source of randomness");
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

pub fn authenticates(line: &str, token: &str) -> bool {
    let given = serde_json::from_str::<Value>(line)
        .ok()
        .and_then(|v| v.get("token").and_then(Value::as_str).map(str::to_string));
    given.is_some_and(|given| {
        given.len() == token.len() && given.bytes().zip(token.bytes()).fold(0, |acc, (a, b)| acc | (a ^ b)) == 0
    })
}

/// Writes where to connect, readable by this user only.
pub fn write_connection_file(path: &Path, port: u16, token: &str) -> std::io::Result<()> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(path)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        file.set_permissions(std::fs::Permissions::from_mode(0o600))?;
    }
    file.write_all(
        serde_json::json!({ "port": port, "token": token })
            .to_string()
            .as_bytes(),
    )
}

type Clients = Arc<Mutex<Vec<TcpStream>>>;

/// A line back to the one client that sent a request.
#[derive(Clone)]
pub struct Reply(Arc<Mutex<TcpStream>>);

impl Reply {
    pub fn send(&self, line: &str) {
        let mut stream = self.0.lock().unwrap();
        let _ = writeln!(stream, "{line}").and_then(|_| stream.flush());
    }
}

pub const HELLO: &str = r#"{"type":"hello"}"#;

/// The longest login line read before giving up on a client.
const MAX_LOGIN: u64 = 4096;
/// How long a client may take to log in.
const LOGIN_TIMEOUT: Duration = Duration::from_secs(3);
/// A client that cannot take an event this fast is dropped, so it never holds up the overlay.
const WRITE_TIMEOUT: Duration = Duration::from_millis(250);

/// The listening socket and the clients that passed the token check. Dropping it closes both.
pub struct RemoteHub {
    port: u16,
    clients: Clients,
    closed: Arc<AtomicBool>,
}

impl RemoteHub {
    pub fn start(
        token: String,
        on_action: impl Fn(RemoteAction, Reply) + Send + Sync + 'static,
    ) -> std::io::Result<Self> {
        let listener = TcpListener::bind(("127.0.0.1", 0))?;
        let port = listener.local_addr()?.port();
        let clients: Clients = Arc::default();
        let closed = Arc::new(AtomicBool::new(false));
        let hub = Hub {
            token,
            clients: clients.clone(),
            closed: closed.clone(),
            on_action: Arc::new(on_action),
        };
        thread::spawn(move || {
            for stream in listener.incoming().map_while(Result::ok) {
                if hub.closed.load(Ordering::SeqCst) {
                    break;
                }
                let hub = hub.clone();
                thread::spawn(move || hub.serve(stream));
            }
        });
        Ok(Self { port, clients, closed })
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    /// Sends a line from the bridge to every client as `for_remote` makes it: without what only the overlay
    /// may show, and not at all when that cannot be taken out.
    pub fn relay(&self, line: &str) {
        if let Some(sent) = for_remote(line) {
            self.broadcast(&sent);
        }
    }

    /// Sends a line to every client; clients that went away or stopped reading are forgotten.
    pub fn broadcast(&self, line: &str) {
        self.clients
            .lock()
            .unwrap()
            .retain_mut(|client| writeln!(client, "{line}").and_then(|_| client.flush()).is_ok());
    }
}

impl Drop for RemoteHub {
    fn drop(&mut self) {
        // Closing under the clients lock means a client either registers first and is shut down here,
        // or registers after and sees the hub closed.
        let mut clients = self.clients.lock().unwrap();
        self.closed.store(true, Ordering::SeqCst);
        for client in clients.drain(..) {
            let _ = client.shutdown(Shutdown::Both);
        }
        drop(clients);
        // Wakes the listener so it sees it is closed and lets go of the port.
        let _ = TcpStream::connect(("127.0.0.1", self.port));
    }
}

#[derive(Clone)]
struct Hub {
    token: String,
    clients: Clients,
    closed: Arc<AtomicBool>,
    on_action: Arc<dyn Fn(RemoteAction, Reply) + Send + Sync>,
}

impl Hub {
    /// Adds a client, or disconnects it if the hub has closed; its reads then end at once.
    fn register(&self, stream: TcpStream) {
        let mut clients = self.clients.lock().unwrap();
        if self.closed.load(Ordering::SeqCst) {
            let _ = stream.shutdown(Shutdown::Both);
        } else {
            clients.push(stream);
        }
    }

    fn serve(&self, stream: TcpStream) {
        let (Ok(reader), Ok(replies)) = (stream.try_clone(), stream.try_clone()) else {
            return;
        };
        let mut reader = BufReader::new(reader);
        if !self.logs_in(&stream, &mut reader) {
            let _ = stream.shutdown(Shutdown::Both);
            return;
        }
        let _ = stream.set_write_timeout(Some(WRITE_TIMEOUT));
        self.register(stream);
        let reply = Reply(Arc::new(Mutex::new(replies)));
        reply.send(HELLO);
        for line in reader.lines().map_while(Result::ok) {
            if self.closed.load(Ordering::SeqCst) {
                return;
            }
            if let Some(action) = parse_action(&line) {
                (self.on_action)(action, reply.clone());
            }
        }
    }

    /// Reads one bounded login line, within the time allowed.
    fn logs_in(&self, stream: &TcpStream, reader: &mut BufReader<TcpStream>) -> bool {
        if self.closed.load(Ordering::SeqCst) || stream.set_read_timeout(Some(LOGIN_TIMEOUT)).is_err() {
            return false;
        }
        let mut first = String::new();
        let complete = reader.take(MAX_LOGIN).read_line(&mut first).is_ok() && first.ends_with('\n');
        complete && authenticates(&first, &self.token) && stream.set_read_timeout(None).is_ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc;
    use std::time::Duration;

    const WAIT: Duration = Duration::from_secs(5);

    #[test]
    fn a_confirm_reaches_remote_clients_without_its_picture_and_with_everything_else() {
        let line = r#"{"dir":"event","type":"confirm","task":"t1","id":"c2","question":"Click inside the area?","allow":"Allow","preview":"data:image/png;base64,iVBORw0KGgo=","screen_text":["Cell 3"],"target":"the lit cell"}"#;
        let sent: Value = serde_json::from_str(&for_remote(line).unwrap()).unwrap();
        let mut expected: Value = serde_json::from_str(line).unwrap();
        expected.as_object_mut().unwrap().remove("preview");
        expected.as_object_mut().unwrap().remove("screen_text");
        assert_eq!(sent, expected);
        assert!(sent.get("preview").is_none() && sent.get("screen_text").is_none());
        let text = for_remote(line).unwrap();
        assert!(!text.contains("base64") && !text.contains("Cell 3"));
        assert_eq!(sent["target"], "the lit cell");
    }

    #[test]
    fn every_other_line_reaches_remote_clients_byte_for_byte() {
        for line in [
            r#"{"dir":"event","type":"confirm","task":"t1","id":"c1","question":"Send this reply to Mara?","allow":"Send"}"#,
            r#"{"dir":"event","type":"step","task":"t1","n":1,"title":"Open File menu","dry":false,"preview":"x"}"#,
            r#"{"dir":"event",  "type":"thinking","task":"t1"}"#,
            r#"["confirm",{"preview":"x"}]"#,
            "not json",
            "",
        ] {
            assert_eq!(for_remote(line).as_deref(), Some(line));
        }
    }

    #[test]
    fn a_line_that_is_not_json_but_names_the_picture_or_the_windows_text_is_not_sent() {
        for line in [
            r#"{"dir":"event","type":"confirm","task":"t1","id":"c2","preview":"data:image/jpeg;base64,/9j/AAAA"#,
            r#"{"dir":"event","type":"confirm","preview":"data:image/png;base64,iVBOR",}"#,
            r#"{"dir":"event","type":"confirm","screen_text":["Cell 3"]"#,
            r#"garbage "preview" garbage"#,
        ] {
            assert!(serde_json::from_str::<Value>(line).is_err(), "{line}");
            assert_eq!(for_remote(line), None, "{line}");
        }
        assert_eq!(for_remote("{broken").as_deref(), Some("{broken"));
    }

    #[test]
    fn the_hub_relays_bridge_lines_as_for_remote_makes_them() {
        let hub = RemoteHub::start("secret".into(), |_, _| {}).unwrap();
        let (_stream, mut reader) = connect(hub.port(), "secret");
        let mut hello = String::new();
        reader.read_line(&mut hello).unwrap();
        let confirm = r#"{"dir":"event","type":"confirm","task":"t1","id":"c2","question":"Click?","allow":"Allow","preview":"data:image/png;base64,iVBORw0KGgo=","screen_text":["Cell 3"],"target":"the lit cell"}"#;
        hub.relay(confirm);
        hub.relay(r#"{"dir":"event","type":"confirm","preview":"data:image/png;base64,iVBOR"#);
        hub.relay(r#"{"dir":"event","type":"thinking","task":"t1"}"#);
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        assert_eq!(line.trim(), for_remote(confirm).unwrap());
        assert!(!line.contains("base64") && !line.contains("Cell 3") && line.contains("the lit cell"));
        // The broken line with a picture never reached the client: the next line is the one after it.
        line.clear();
        reader.read_line(&mut line).unwrap();
        assert_eq!(line.trim(), r#"{"dir":"event","type":"thinking","task":"t1"}"#);
    }

    #[test]
    fn hands_events_reach_remote_clients_unchanged() {
        for line in [
            r#"{"dir":"event","type":"hands","task":"t1","state":"busy","agreement":"a1","until_ms":1765900000000}"#,
            r#"{"dir":"event","type":"hands","task":"t1","state":"free","agreement":"a1"}"#,
        ] {
            assert_eq!(for_remote(line).as_deref(), Some(line));
        }
    }

    #[test]
    fn a_remote_client_can_send_only_the_closed_set_of_actions_and_never_hands_or_hands_ready() {
        let accepted = [
            r#"{"type":"run_task","text":"x"}"#,
            r#"{"type":"begin","text":"x","mode":"dry"}"#,
            r#"{"type":"step","task":"t1","id":"s1","title":"x","code":"print(1)"}"#,
            r#"{"type":"finish","task":"t1","summary":"ok"}"#,
            r#"{"type":"stop"}"#,
            r#"{"type":"set_mode","mode":"guide"}"#,
            // Extra fields that name the agreement change nothing about what goes out.
            r#"{"type":"step","task":"t1","id":"s1","title":"x","code":"x","dir":"command","agreement":"a1","ok":true}"#,
            r#"{"type":"stop","dir":"command","task":"t1","agreement":"a1","ok":true}"#,
        ];
        for line in accepted {
            let action = parse_action(line).unwrap_or_else(|| panic!("refused {line}"));
            if let Some(request) = action.overlay_request() {
                let kind = request["type"].as_str().unwrap();
                assert!(["run_task", "drive", "stop", "set_mode"].contains(&kind), "{line} -> {kind}");
                assert!(request.get("agreement").is_none() && request.get("ok").is_none(), "{line}");
            }
            if let Some(command) = action.bridge_line() {
                let command: Value = serde_json::from_str(&command).unwrap();
                let kind = command["type"].as_str().unwrap();
                assert!(["step", "finish"].contains(&kind), "{line} -> {kind}");
                assert!(command.get("agreement").is_none() && command.get("ok").is_none(), "{line}");
            }
            assert!(action.overlay_request().is_some() != action.bridge_line().is_some(), "{line}");
        }
        for line in [
            r#"{"type":"hands_ready","task":"t1","agreement":"a1","ok":true}"#,
            r#"{"dir":"command","type":"hands_ready","task":"t1","agreement":"a1","ok":true}"#,
            r#"{"type":"hands","task":"t1","state":"free","agreement":"a1"}"#,
            r#"{"dir":"event","type":"hands","task":"t1","state":"busy","agreement":"a1","until_ms":1}"#,
            r#"{"type":"keys_ready","task":"t1"}"#,
            r#"{"type":"answer","task":"t1","id":"c1","allow":true}"#,
        ] {
            assert_eq!(parse_action(line), None, "{line}");
        }
    }

    #[test]
    fn reads_a_run_task_with_its_mode() {
        assert_eq!(
            parse_action(r#"{"type":"run_task","text":"Export it","mode":"dry"}"#),
            Some(RemoteAction::RunTask {
                text: "Export it".into(),
                mode: "dry".into()
            })
        );
    }

    #[test]
    fn a_run_task_without_a_mode_acts() {
        assert_eq!(
            parse_action(r#"{"type":"run_task","text":"Export it"}"#),
            Some(RemoteAction::RunTask {
                text: "Export it".into(),
                mode: "act".into()
            })
        );
    }

    #[test]
    fn refuses_an_empty_task_or_an_unknown_mode() {
        assert_eq!(parse_action(r#"{"type":"run_task","text":"  "}"#), None);
        assert_eq!(parse_action(r#"{"type":"run_task","text":"x","mode":"fly"}"#), None);
        assert_eq!(parse_action(r#"{"type":"set_mode","mode":"fly"}"#), None);
    }

    #[test]
    fn reads_stop_and_set_mode() {
        assert_eq!(parse_action(r#"{"type":"stop"}"#), Some(RemoteAction::Stop));
        assert_eq!(
            parse_action(r#"{"type":"set_mode","mode":"guide"}"#),
            Some(RemoteAction::SetMode("guide".into()))
        );
    }

    #[test]
    fn reads_a_begin_with_its_mode_acting_unless_told() {
        assert_eq!(
            parse_action(r#"{"type":"begin","text":"Mail it to Dana"}"#),
            Some(RemoteAction::Begin {
                text: "Mail it to Dana".into(),
                mode: "act".into()
            })
        );
        assert_eq!(parse_action(r#"{"type":"begin","text":" "}"#), None);
        assert_eq!(parse_action(r#"{"type":"begin","text":"x","mode":"fly"}"#), None);
    }

    #[test]
    fn a_step_needs_its_task_id_and_code() {
        let step = r#"{"type":"step","task":"t1","id":"s1","title":"Look","code":"computer.read()"}"#;
        assert_eq!(
            parse_action(step),
            Some(RemoteAction::Step {
                task: "t1".into(),
                id: "s1".into(),
                title: "Look".into(),
                code: "computer.read()".into()
            })
        );
        assert_eq!(
            parse_action(r#"{"type":"step","task":"t1","id":"s1","title":"Look","code":" "}"#),
            None
        );
        assert_eq!(
            parse_action(r#"{"type":"step","task":"t1","title":"Look","code":"x"}"#),
            None
        );
    }

    #[test]
    fn a_step_and_a_finish_go_to_the_bridge_as_commands_and_nothing_else_does() {
        let step = parse_action(r#"{"type":"step","task":"t1","id":"s1","title":"Look","code":"x()"}"#).unwrap();
        let line: Value = serde_json::from_str(&step.bridge_line().unwrap()).unwrap();
        assert_eq!(
            line,
            serde_json::json!({"dir":"command","type":"step","task":"t1","id":"s1","title":"Look","code":"x()"})
        );
        let finish = parse_action(r#"{"type":"finish","task":"t1","summary":"Sent"}"#).unwrap();
        let line: Value = serde_json::from_str(&finish.bridge_line().unwrap()).unwrap();
        assert_eq!(
            line,
            serde_json::json!({"dir":"command","type":"finish","task":"t1","summary":"Sent"})
        );
        assert_eq!(RemoteAction::Stop.bridge_line(), None);
    }

    #[test]
    fn a_begin_reaches_the_overlay_as_a_drive_and_waits_like_a_run_task() {
        let begin = parse_action(r#"{"type":"begin","text":"Mail it","mode":"guide"}"#).unwrap();
        assert!(begin.starts_task());
        assert_eq!(
            begin.overlay_request(),
            Some(serde_json::json!({"type":"drive","text":"Mail it","mode":"guide"}))
        );
        let run = parse_action(r#"{"type":"run_task","text":"Export it"}"#).unwrap();
        assert!(run.starts_task());
        assert_eq!(
            run.overlay_request(),
            Some(serde_json::json!({"type":"run_task","text":"Export it","mode":"act"}))
        );
        assert!(!RemoteAction::Stop.starts_task());
        assert_eq!(
            RemoteAction::Stop.overlay_request(),
            Some(serde_json::json!({"type":"stop"}))
        );
    }

    #[test]
    fn a_step_and_a_finish_never_reach_the_overlay() {
        let step = parse_action(r#"{"type":"step","task":"t1","id":"s1","title":"","code":"x()"}"#).unwrap();
        assert_eq!(step.overlay_request(), None);
        assert!(!step.starts_task());
        let finish = parse_action(r#"{"type":"finish","task":"t1","summary":""}"#).unwrap();
        assert_eq!(finish.overlay_request(), None);
    }

    #[test]
    fn only_a_reply_line_names_a_client_to_answer() {
        assert_eq!(
            reply_id(r#"{"dir":"reply","type":"step_result","id":"s1"}"#),
            Some("s1".into())
        );
        assert_eq!(reply_id(r#"{"dir":"event","type":"step","id":"s1"}"#), None);
        assert_eq!(reply_id("garbage"), None);
    }

    #[test]
    fn ignores_anything_else() {
        assert_eq!(parse_action("garbage"), None);
        assert_eq!(parse_action(r#"{"type":"answer","allow":true}"#), None);
    }

    #[test]
    fn a_token_is_long_and_differs_each_time() {
        let (a, b) = (new_token(), new_token());
        assert_eq!(a.len(), 64);
        assert_ne!(a, b);
    }

    #[test]
    fn only_the_exact_token_authenticates() {
        assert!(authenticates(r#"{"token":"abc"}"#, "abc"));
        assert!(!authenticates(r#"{"token":"abd"}"#, "abc"));
        assert!(!authenticates("abc", "abc"));
    }

    /// True for a connection the other side closed; false for a timeout.
    fn closed(result: std::io::Result<usize>) -> bool {
        use std::io::ErrorKind::{ConnectionAborted, ConnectionReset};
        match result {
            Ok(0) => true,
            Err(error) => matches!(error.kind(), ConnectionReset | ConnectionAborted),
            Ok(_) => false,
        }
    }

    fn connect(port: u16, token: &str) -> (TcpStream, BufReader<TcpStream>) {
        let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
        stream.set_read_timeout(Some(WAIT)).unwrap();
        writeln!(stream, r#"{{"token":"{token}"}}"#).unwrap();
        let reader = BufReader::new(stream.try_clone().unwrap());
        (stream, reader)
    }

    #[test]
    fn a_client_with_the_token_can_start_a_task_and_hears_events() {
        let (tx, rx) = mpsc::channel();
        let tx = Mutex::new(tx);
        let hub = RemoteHub::start("secret".into(), move |action, _reply| {
            tx.lock().unwrap().send(action).unwrap()
        })
        .unwrap();
        let (mut stream, mut reader) = connect(hub.port(), "secret");
        let mut hello = String::new();
        reader.read_line(&mut hello).unwrap();
        writeln!(stream, r#"{{"type":"stop"}}"#).unwrap();
        assert_eq!(rx.recv_timeout(WAIT).unwrap(), RemoteAction::Stop);
        hub.broadcast(r#"{"dir":"event","type":"thinking","task":"t1"}"#);
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        assert_eq!(line.trim(), r#"{"dir":"event","type":"thinking","task":"t1"}"#);
    }

    #[test]
    fn a_client_without_the_token_is_dropped_and_cannot_act() {
        let (tx, rx) = mpsc::channel();
        let tx = Mutex::new(tx);
        let hub = RemoteHub::start("secret".into(), move |action, _reply| {
            tx.lock().unwrap().send(action).unwrap()
        })
        .unwrap();
        let (mut stream, mut reader) = connect(hub.port(), "wrong");
        let _ = writeln!(stream, r#"{{"type":"stop"}}"#);
        assert!(rx.recv_timeout(Duration::from_millis(300)).is_err());
        hub.broadcast("event");
        let mut line = String::new();
        assert_eq!(reader.read_line(&mut line).unwrap_or(0), 0);
    }

    #[test]
    fn a_client_with_the_token_is_greeted_so_it_knows_it_got_in() {
        let hub = RemoteHub::start("secret".into(), |_, _| {}).unwrap();
        let (_stream, mut reader) = connect(hub.port(), "secret");
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        assert_eq!(line.trim(), r#"{"type":"hello"}"#);
    }

    #[test]
    fn a_reply_reaches_the_client_that_asked() {
        let hub = RemoteHub::start("secret".into(), |_, reply: Reply| {
            reply.send(r#"{"type":"accepted","task":"t1"}"#)
        })
        .unwrap();
        let (mut stream, mut reader) = connect(hub.port(), "secret");
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        writeln!(stream, r#"{{"type":"run_task","text":"x"}}"#).unwrap();
        line.clear();
        reader.read_line(&mut line).unwrap();
        assert_eq!(line.trim(), r#"{"type":"accepted","task":"t1"}"#);
    }

    #[test]
    fn closing_the_hub_disconnects_its_clients() {
        let hub = RemoteHub::start("secret".into(), |_, _| {}).unwrap();
        let (_stream, mut reader) = connect(hub.port(), "secret");
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        drop(hub);
        line.clear();
        assert!(closed(reader.read_line(&mut line)));
    }

    #[test]
    fn a_client_that_logs_in_while_the_hub_closes_is_disconnected() {
        let hub = RemoteHub::start("secret".into(), |_, _| {}).unwrap();
        let mut stream = TcpStream::connect(("127.0.0.1", hub.port())).unwrap();
        stream.set_read_timeout(Some(WAIT)).unwrap();
        // Lets the hub accept the connection and wait for the token before it closes.
        thread::sleep(Duration::from_millis(200));
        drop(hub);
        let _ = writeln!(stream, r#"{{"token":"secret"}}"#);
        let mut line = String::new();
        assert!(closed(BufReader::new(stream).read_line(&mut line)), "got {line:?}");
    }

    #[test]
    fn a_closed_hub_takes_no_new_requests_even_with_the_old_token() {
        let (tx, rx) = mpsc::channel();
        let tx = Mutex::new(tx);
        let hub = RemoteHub::start("secret".into(), move |action, _| {
            tx.lock().unwrap().send(action).unwrap()
        })
        .unwrap();
        let port = hub.port();
        drop(hub);
        if let Ok(mut stream) = TcpStream::connect(("127.0.0.1", port)) {
            let _ = writeln!(stream, r#"{{"token":"secret"}}"#);
            let _ = writeln!(stream, r#"{{"type":"stop"}}"#);
        }
        assert!(rx.recv_timeout(Duration::from_millis(300)).is_err());
    }

    #[test]
    fn a_login_line_that_never_ends_is_cut_off() {
        let hub = RemoteHub::start("secret".into(), |_, _| {}).unwrap();
        let mut stream = TcpStream::connect(("127.0.0.1", hub.port())).unwrap();
        stream.set_read_timeout(Some(WAIT)).unwrap();
        let _ = stream.write_all(&vec![b'a'; 64 * 1024]);
        let mut rest = Vec::new();
        assert!(closed(std::io::Read::read_to_end(&mut stream, &mut rest)));
    }

    #[cfg(unix)]
    #[test]
    fn the_connection_file_is_private_to_the_user() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("sub").join("mcp.json");
        write_connection_file(&path, 4242, "secret").unwrap();
        let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
        let value: Value = serde_json::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap();
        assert_eq!(
            (value["port"].as_u64(), value["token"].as_str()),
            (Some(4242), Some("secret"))
        );
    }

    #[test]
    fn a_task_from_another_agent_is_turned_down_when_busy_or_when_private_mode_has_no_app() {
        let reason = |busy, shared| {
            rejection(busy, shared)
                .map(|line| serde_json::from_str::<serde_json::Value>(&line).unwrap()["reason"].clone())
        };
        assert_eq!(reason(true, None), Some("busy".into()));
        assert_eq!(reason(false, Some("")), Some(NO_SHARED_APP.into()));
        assert_eq!(reason(true, Some("")), Some(NO_SHARED_APP.into()));
        assert_eq!(rejection(false, None), None);
        assert_eq!(rejection(false, Some("Mail")), None);
        assert_eq!(
            rejection(true, Some("Mail")).unwrap(),
            r#"{"reason":"busy","type":"rejected"}"#
        );
    }
}
