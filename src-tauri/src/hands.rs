//! While an area agreement is in force ("hands busy"), the agent clicks at screen positions inside the area, and
//! the bar must not take those clicks. The core makes the bar let mouse events through, holds Esc as the stop
//! key and collapses the overlay to the pill; only once all of that holds does it tell the bridge it may click.
//! Everything that ends the agreement, or could leave the bar unclickable behind a button the person must press,
//! puts the bar back first.
//!
//! The window and shortcut operations go through `Host`, so the rules here are tested without a window.

use serde_json::{json, Value};

/// How long past the agreement's own end the bar stays click-through without hearing `free`.
pub const GRACE_MS: u64 = 5_000;
/// The longest the bar stays click-through, however long the agreement says it lasts.
pub const CAP_MS: u64 = 300_000;

/// The window and shortcut operations the state machine needs.
pub trait Host {
    /// Holds Esc as a global shortcut for the agreement. On error nothing has changed.
    fn hold_esc(&mut self) -> Result<(), String>;
    /// Lets go of the agreement's hold on Esc; Esc stays held if a running task still wants it.
    fn release_esc(&mut self) -> Result<(), String>;
    /// Hands a bridge-format line to the overlay.
    fn show(&mut self, line: &str) -> Result<(), String>;
    /// Makes the bar let mouse events through (`true`) or take them again (`false`).
    fn click_through(&mut self, on: bool) -> Result<(), String>;
    /// Sends a command line to the bridge.
    fn send(&mut self, line: &str);
    fn log(&mut self, message: &str);
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Busy {
    task: String,
    agreement: String,
    deadline_ms: u64,
}

/// What became of a line from the bridge.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Received {
    /// Shown to the overlay as it is, after anything it ended was put back.
    Forward,
    /// For the core alone: the overlay was told what it needs already.
    Consumed,
}

#[derive(Debug, Default)]
pub struct Hands {
    /// The task the bridge was last given and has not ended.
    running: Option<String>,
    /// The task and id of a question on screen that has not been answered.
    confirm: Option<(String, String)>,
    busy: Option<Busy>,
}

fn field<'a>(value: &'a Value, name: &str) -> Option<&'a str> {
    value.get(name).and_then(Value::as_str)
}

/// The command that answers a `busy`.
pub fn ready_command(task: &str, agreement: &str, ok: bool) -> String {
    json!({ "dir": "command", "type": "hands_ready", "task": task, "agreement": agreement, "ok": ok }).to_string()
}

fn hands_line(task: &str, state: &str, agreement: &str) -> Value {
    json!({ "dir": "event", "type": "hands", "task": task, "state": state, "agreement": agreement })
}

/// Events of the busy task that must never be shown over a bar that lets clicks through.
const RESTORE_ON: [&str; 5] = ["confirm", "failed", "done", "stopped", "paused"];
const ENDINGS: [&str; 3] = ["done", "failed", "stopped"];
/// Commands that start new work, or stop the old: the agreement they follow is over.
const NEW_WORK: [&str; 4] = ["start", "follow_up", "drive", "stop"];

/// True for the bridge lines `Hands::received` acts on, which must reach it before the overlay sees them.
pub fn concerns(line: &str) -> bool {
    let Ok(value) = serde_json::from_str::<Value>(line) else { return false };
    field(&value, "dir") == Some("event")
        && field(&value, "type").is_some_and(|kind| kind == "hands" || RESTORE_ON.contains(&kind))
}

impl Hands {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn is_busy(&self) -> bool {
        self.busy.is_some()
    }

    /// When the bar must be put back even without a `free`, while it lets clicks through.
    pub fn deadline_ms(&self) -> Option<u64> {
        self.busy.as_ref().map(|busy| busy.deadline_ms)
    }

    /// Call with every command line handed to the bridge, before it is sent.
    pub fn sent(&mut self, line: &str, host: &mut dyn Host) {
        let Ok(value) = serde_json::from_str::<Value>(line) else { return };
        let Some(kind) = field(&value, "type") else { return };
        if NEW_WORK.contains(&kind) {
            self.restore(host);
            self.confirm = None;
            if kind != "stop" {
                self.running = field(&value, "task").map(str::to_string);
            }
        } else if kind == "answer" {
            let asked = (field(&value, "task"), field(&value, "id"));
            if self.confirm.as_ref().is_some_and(|(t, i)| asked == (Some(t.as_str()), Some(i.as_str()))) {
                self.confirm = None;
            }
        }
    }

    /// A remote client asked for new work (run_task, begin, stop): the agreement is over.
    pub fn remote_instruction(&mut self, host: &mut dyn Host) {
        self.restore(host);
    }

    /// The bridge process exited or its output closed: nothing it agreed to holds any more.
    pub fn bridge_gone(&mut self, host: &mut dyn Host) {
        self.restore(host);
        self.running = None;
        self.confirm = None;
    }

    /// Puts the bar back once the hard cap has passed.
    pub fn tick(&mut self, now_ms: u64, host: &mut dyn Host) {
        if self.busy.as_ref().is_some_and(|busy| now_ms >= busy.deadline_ms) {
            host.log("the area agreement outlived its limit; the bar takes clicks again");
            self.restore(host);
        }
    }

    /// Call with every line the bridge writes, before the overlay sees it.
    pub fn received(&mut self, line: &str, now_ms: u64, host: &mut dyn Host) -> Received {
        let Ok(value) = serde_json::from_str::<Value>(line) else {
            return Received::Forward;
        };
        if field(&value, "dir") != Some("event") {
            return Received::Forward;
        }
        let (Some(kind), Some(task)) = (field(&value, "type"), field(&value, "task")) else {
            return Received::Forward;
        };
        if kind == "hands" {
            self.hands(&value, task, now_ms, host);
            return Received::Consumed;
        }
        if RESTORE_ON.contains(&kind) && self.busy.as_ref().is_some_and(|busy| busy.task == task) {
            self.restore(host);
        }
        if kind == "confirm" {
            if let Some(id) = field(&value, "id") {
                self.confirm = Some((task.to_string(), id.to_string()));
            }
        }
        if ENDINGS.contains(&kind) {
            if self.running.as_deref() == Some(task) {
                self.running = None;
            }
            if self.confirm.as_ref().is_some_and(|(t, _)| t == task) {
                self.confirm = None;
            }
        }
        Received::Forward
    }

    fn hands(&mut self, value: &Value, task: &str, now_ms: u64, host: &mut dyn Host) {
        let Some(agreement) = field(value, "agreement") else { return };
        // Any state other than busy is free: a stale or unknown state never leaves the bar unclickable.
        if field(value, "state") != Some("busy") {
            if self.busy.as_ref().is_some_and(|busy| busy.task == task && busy.agreement == agreement) {
                self.restore(host);
            }
            return;
        }
        if let Some(busy) = &self.busy {
            // The same agreement again changes nothing; another one while this holds is refused.
            if busy.task != task || busy.agreement != agreement {
                host.send(&ready_command(task, agreement, false));
            }
            return;
        }
        let ok = self.begin(task, agreement, value.get("until_ms").and_then(Value::as_u64), now_ms, host);
        host.send(&ready_command(task, agreement, ok));
    }

    /// Esc, the pill, then the click-through; on any failure what was done is undone.
    fn begin(&mut self, task: &str, agreement: &str, until_ms: Option<u64>, now_ms: u64, host: &mut dyn Host) -> bool {
        if self.confirm.is_some() {
            host.log("refused an area agreement: a question is on screen");
            return false;
        }
        if self.running.as_deref() != Some(task) {
            host.log("refused an area agreement for a task that is not running");
            return false;
        }
        if let Err(error) = host.hold_esc() {
            host.log(&format!("refused an area agreement: could not hold Esc: {error}"));
            return false;
        }
        if let Err(error) = host.show(&busy_line(task, agreement)) {
            host.log(&format!("refused an area agreement: could not show the pill: {error}"));
            self.undo_esc(host);
            return false;
        }
        if let Err(error) = host.click_through(true) {
            host.log(&format!("refused an area agreement: the bar cannot let clicks through: {error}"));
            if let Err(error) = host.show(&hands_line(task, "free", agreement).to_string()) {
                host.log(&format!("could not put the pill back: {error}"));
            }
            self.undo_esc(host);
            return false;
        }
        let cap = now_ms.saturating_add(CAP_MS);
        let deadline_ms = until_ms.map_or(cap, |until| until.saturating_add(GRACE_MS).min(cap));
        self.busy = Some(Busy { task: task.into(), agreement: agreement.into(), deadline_ms });
        true
    }

    fn undo_esc(&mut self, host: &mut dyn Host) {
        if let Err(error) = host.release_esc() {
            host.log(&format!("could not let go of Esc: {error}"));
        }
    }

    /// The bar takes clicks again, Esc goes back to what the task wants, and the overlay hears `free`; when any
    /// of that fails, the overlay's `free` carries a notice to show on the pill.
    fn restore(&mut self, host: &mut dyn Host) {
        let Some(busy) = self.busy.take() else { return };
        let mut failures = Vec::new();
        if let Err(error) = host.click_through(false) {
            failures.push(format!("the bar may not take clicks ({error})"));
        }
        if let Err(error) = host.release_esc() {
            failures.push(format!("Esc may still be held ({error})"));
        }
        let mut line = hands_line(&busy.task, "free", &busy.agreement);
        if !failures.is_empty() {
            let message = failures.join("; ");
            host.log(&format!("could not undo the area agreement: {message}"));
            line["notice"] = json!(format!("openSkydive could not be made clickable again: {message}. Restart it if it stays so."));
        }
        if let Err(error) = host.show(&line.to_string()) {
            host.log(&format!("could not tell the overlay the area agreement is over: {error}"));
        }
    }
}

fn busy_line(task: &str, agreement: &str) -> String {
    hands_line(task, "busy", agreement).to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[derive(Default)]
    struct FakeHost {
        /// Every operation, in order.
        calls: Vec<String>,
        esc_fails: bool,
        show_fails: bool,
        through_on_fails: bool,
        through_off_fails: bool,
        esc_held: bool,
        through: bool,
        shown: Vec<Value>,
        sent: Vec<Value>,
        logs: Vec<String>,
    }

    impl Host for FakeHost {
        fn hold_esc(&mut self) -> Result<(), String> {
            self.calls.push("hold_esc".into());
            if self.esc_fails {
                return Err("taken".into());
            }
            self.esc_held = true;
            Ok(())
        }
        fn release_esc(&mut self) -> Result<(), String> {
            self.calls.push("release_esc".into());
            self.esc_held = false;
            Ok(())
        }
        fn show(&mut self, line: &str) -> Result<(), String> {
            let value: Value = serde_json::from_str(line).unwrap();
            self.calls.push(format!("show {}", value["type"].as_str().unwrap()));
            if self.show_fails {
                return Err("no window".into());
            }
            self.shown.push(value);
            Ok(())
        }
        fn click_through(&mut self, on: bool) -> Result<(), String> {
            self.calls.push(format!("click_through {on}"));
            if (on && self.through_on_fails) || (!on && self.through_off_fails) {
                return Err("refused".into());
            }
            self.through = on;
            Ok(())
        }
        fn send(&mut self, line: &str) {
            self.calls.push("send".into());
            self.sent.push(serde_json::from_str(line).unwrap());
        }
        fn log(&mut self, message: &str) {
            self.logs.push(message.into());
        }
    }

    const NOW: u64 = 1_000_000;
    const START: &str = r#"{"dir":"command","type":"start","task":"t1","text":"x","mode":"act"}"#;

    fn busy(task: &str, agreement: &str, until_ms: u64) -> String {
        json!({"dir":"event","type":"hands","task":task,"state":"busy","agreement":agreement,"until_ms":until_ms})
            .to_string()
    }

    fn free(task: &str, agreement: &str) -> String {
        json!({"dir":"event","type":"hands","task":task,"state":"free","agreement":agreement}).to_string()
    }

    fn event(kind: &str) -> String {
        json!({"dir":"event","type":kind,"task":"t1","id":"c1","question":"q","allow":"Allow","reason":"r","detail":"d","summary":"s","steps":1,"resumable":true}).to_string()
    }

    fn running() -> (Hands, FakeHost) {
        let mut hands = Hands::new();
        let mut host = FakeHost::default();
        hands.sent(START, &mut host);
        (hands, host)
    }

    /// A task with an agreement in force; the host's record starts empty.
    fn in_force() -> (Hands, FakeHost) {
        let (mut hands, mut host) = running();
        assert_eq!(hands.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host), Received::Consumed);
        assert!(hands.is_busy());
        host.calls.clear();
        host.shown.clear();
        host.sent.clear();
        (hands, host)
    }

    fn ready(ok: bool) -> Value {
        json!({"dir":"command","type":"hands_ready","task":"t1","agreement":"a1","ok":ok})
    }

    fn assert_restored(hands: &Hands, host: &FakeHost) {
        assert!(!hands.is_busy());
        assert!(!host.through && !host.esc_held);
        assert_eq!(host.shown.last().unwrap(), &json!({"dir":"event","type":"hands","task":"t1","state":"free","agreement":"a1"}));
    }

    #[test]
    fn busy_holds_esc_shows_the_pill_lets_clicks_through_and_then_says_ready() {
        let (mut hands, mut host) = running();
        let consumed = hands.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(consumed, Received::Consumed);
        assert_eq!(host.calls, ["hold_esc", "show hands", "click_through true", "send"]);
        assert_eq!(host.shown, [json!({"dir":"event","type":"hands","task":"t1","state":"busy","agreement":"a1"})]);
        assert_eq!(host.sent, [ready(true)]);
        assert!(host.through && host.esc_held && hands.is_busy());
        assert_eq!(hands.deadline_ms(), Some(NOW + 30_000 + GRACE_MS));
    }

    #[test]
    fn busy_is_refused_while_a_question_is_on_screen() {
        let (mut hands, mut host) = running();
        hands.received(&event("confirm"), NOW, &mut host);
        hands.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(host.calls, ["send"]);
        assert_eq!(host.sent, [ready(false)]);
        assert!(!hands.is_busy());
    }

    #[test]
    fn an_answered_question_no_longer_blocks_busy() {
        let (mut hands, mut host) = running();
        hands.received(&event("confirm"), NOW, &mut host);
        hands.sent(r#"{"dir":"command","type":"answer","task":"t1","id":"c1","allow":true}"#, &mut host);
        hands.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(host.sent, [ready(true)]);
    }

    #[test]
    fn busy_is_refused_for_a_task_that_is_not_running() {
        let (mut hands, mut host) = running();
        hands.received(&busy("t9", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(host.calls, ["send"]);
        assert_eq!(host.sent[0]["ok"], false);
        let mut idle = Hands::new();
        let mut host = FakeHost::default();
        idle.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(host.sent, [ready(false)]);
        assert!(!idle.is_busy());
    }

    #[test]
    fn when_esc_cannot_be_held_nothing_changes_and_the_answer_is_no() {
        let (mut hands, mut host) = running();
        host.esc_fails = true;
        hands.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(host.calls, ["hold_esc", "send"]);
        assert_eq!(host.sent, [ready(false)]);
        assert!(!hands.is_busy() && !host.through && !host.esc_held && host.shown.is_empty());
    }

    #[test]
    fn when_the_bar_cannot_let_clicks_through_esc_and_the_pill_are_undone_and_the_answer_is_no() {
        let (mut hands, mut host) = running();
        host.through_on_fails = true;
        hands.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(
            host.calls,
            ["hold_esc", "show hands", "click_through true", "show hands", "release_esc", "send"]
        );
        assert_eq!(host.shown.last().unwrap()["state"], "free");
        assert_eq!(host.sent, [ready(false)]);
        assert!(!hands.is_busy() && !host.through && !host.esc_held);
    }

    #[test]
    fn when_the_pill_cannot_be_shown_esc_is_let_go_and_the_answer_is_no() {
        let (mut hands, mut host) = running();
        host.show_fails = true;
        hands.received(&busy("t1", "a1", NOW + 30_000), NOW, &mut host);
        assert_eq!(host.calls, ["hold_esc", "show hands", "release_esc", "send"]);
        assert_eq!(host.sent, [ready(false)]);
        assert!(!hands.is_busy() && !host.through && !host.esc_held);
    }

    #[test]
    fn free_for_the_agreement_restores() {
        let (mut hands, mut host) = in_force();
        assert_eq!(hands.received(&free("t1", "a1"), NOW, &mut host), Received::Consumed);
        assert_eq!(host.calls, ["click_through false", "release_esc", "show hands"]);
        assert_restored(&hands, &host);
    }

    #[test]
    fn an_unknown_state_counts_as_free() {
        let (mut hands, mut host) = in_force();
        let line = r#"{"dir":"event","type":"hands","task":"t1","state":"later","agreement":"a1"}"#;
        hands.received(line, NOW, &mut host);
        assert_restored(&hands, &host);
    }

    #[test]
    fn free_for_another_agreement_and_a_second_busy_are_ignored() {
        let (mut hands, mut host) = in_force();
        hands.received(&free("t1", "a2"), NOW, &mut host);
        hands.received(&free("t2", "a1"), NOW, &mut host);
        hands.received(&busy("t1", "a1", NOW + 60_000), NOW, &mut host);
        assert!(host.calls.is_empty(), "{:?}", host.calls);
        assert!(hands.is_busy() && host.sent.is_empty());
        assert_eq!(hands.deadline_ms(), Some(NOW + 30_000 + GRACE_MS));
        // Another agreement while this one holds is refused, and this one stays.
        hands.received(&busy("t1", "a2", NOW + 60_000), NOW, &mut host);
        assert_eq!(host.calls, ["send"]);
        assert_eq!(host.sent[0], json!({"dir":"command","type":"hands_ready","task":"t1","agreement":"a2","ok":false}));
        assert!(hands.is_busy());
    }

    #[test]
    fn each_event_that_ends_or_interrupts_the_task_restores_before_it_is_shown() {
        for kind in ["confirm", "failed", "done", "stopped", "paused"] {
            let (mut hands, mut host) = in_force();
            // The caller shows the line once `received` returns; everything to put the bar back came first.
            assert_eq!(hands.received(&event(kind), NOW, &mut host), Received::Forward, "{kind}");
            assert_eq!(host.calls, ["click_through false", "release_esc", "show hands"], "{kind}");
            assert_restored(&hands, &host);
        }
    }

    #[test]
    fn events_of_another_task_or_of_progress_leave_the_agreement_alone() {
        let (mut hands, mut host) = in_force();
        hands.received(r#"{"dir":"event","type":"done","task":"t2","summary":"s","steps":1}"#, NOW, &mut host);
        hands.received(r#"{"dir":"event","type":"step","task":"t1","n":1,"title":"x","dry":false}"#, NOW, &mut host);
        hands.received(r#"{"dir":"event","type":"thinking","task":"t1"}"#, NOW, &mut host);
        hands.received("Traceback", NOW, &mut host);
        assert!(hands.is_busy() && host.calls.is_empty());
    }

    #[test]
    fn the_bridge_going_away_restores() {
        let (mut hands, mut host) = in_force();
        hands.bridge_gone(&mut host);
        assert_restored(&hands, &host);
        // And the task it ran is over: a later busy for it is refused.
        hands.received(&busy("t1", "a2", NOW + 30_000), NOW, &mut host);
        assert_eq!(host.sent.last().unwrap()["ok"], false);
    }

    #[test]
    fn a_new_instruction_restores() {
        for line in [
            r#"{"dir":"command","type":"start","task":"t2","text":"x","mode":"act"}"#,
            r#"{"dir":"command","type":"follow_up","task":"t1","text":"x"}"#,
            r#"{"dir":"command","type":"drive","task":"t2","text":"x","mode":"act"}"#,
            r#"{"dir":"command","type":"stop","task":"t1"}"#,
        ] {
            let (mut hands, mut host) = in_force();
            hands.sent(line, &mut host);
            assert_restored(&hands, &host);
        }
        let (mut hands, mut host) = in_force();
        hands.remote_instruction(&mut host);
        assert_restored(&hands, &host);
    }

    #[test]
    fn other_commands_leave_the_agreement_alone() {
        let (mut hands, mut host) = in_force();
        hands.sent(r#"{"dir":"command","type":"set_mode","mode":"act"}"#, &mut host);
        hands.sent(r#"{"dir":"command","type":"keys_ready","task":"t1"}"#, &mut host);
        assert!(hands.is_busy() && host.calls.is_empty());
    }

    #[test]
    fn the_hard_cap_is_the_agreement_end_plus_grace_or_five_minutes_whichever_is_sooner() {
        let (mut hands, mut host) = in_force();
        let deadline = NOW + 30_000 + GRACE_MS;
        hands.tick(deadline - 1, &mut host);
        assert!(hands.is_busy() && host.calls.is_empty());
        hands.tick(deadline, &mut host);
        assert_restored(&hands, &host);
        assert!(!host.logs.is_empty());

        let (mut hands, mut host) = running();
        hands.received(&busy("t1", "a1", NOW + 3_600_000), NOW, &mut host);
        assert_eq!(hands.deadline_ms(), Some(NOW + CAP_MS));
        hands.tick(NOW + CAP_MS, &mut host);
        assert!(!hands.is_busy() && !host.through);

        let (mut hands, mut host) = running();
        hands.received(r#"{"dir":"event","type":"hands","task":"t1","state":"busy","agreement":"a1"}"#, NOW, &mut host);
        assert_eq!(hands.deadline_ms(), Some(NOW + CAP_MS));
    }

    #[test]
    fn a_failed_restore_shows_a_notice_on_the_pill_and_is_logged() {
        let (mut hands, mut host) = in_force();
        host.through_off_fails = true;
        hands.received(&free("t1", "a1"), NOW, &mut host);
        assert!(!hands.is_busy());
        let shown = host.shown.last().unwrap();
        assert_eq!(shown["state"], "free");
        assert!(shown["notice"].as_str().unwrap().contains("could not be made clickable again"));
        assert!(host.logs.iter().any(|log| log.contains("could not undo")));
        // Esc was still let go.
        assert!(!host.esc_held);
    }

    #[test]
    fn the_lines_it_acts_on_are_told_apart_from_the_rest() {
        for kind in ["confirm", "failed", "done", "stopped", "paused"] {
            assert!(concerns(&event(kind)), "{kind}");
        }
        assert!(concerns(&busy("t1", "a1", NOW)) && concerns(&free("t1", "a1")));
        for line in [
            r#"{"dir":"event","type":"step","task":"t1","n":1,"title":"x","dry":false}"#,
            r#"{"dir":"command","type":"hands_ready","task":"t1","agreement":"a1","ok":true}"#,
            "not json",
        ] {
            assert!(!concerns(line), "{line}");
        }
    }

    #[test]
    fn the_ready_command_matches_the_protocol() {
        let value: Value = serde_json::from_str(&ready_command("t1", "a1", true)).unwrap();
        assert_eq!(value, ready(true));
    }
}
