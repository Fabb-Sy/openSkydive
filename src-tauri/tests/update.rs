//! The update check: version compare, installer choice, GitHub's answers and the daily watcher.

use std::cell::RefCell;
use std::collections::VecDeque;
use std::sync::mpsc::{self, Sender};
use std::sync::Mutex;
use std::time::Duration;

use openskydive_lib::update::*;

fn v(text: &str) -> Version {
    Version::parse(text).unwrap()
}

fn release(tag: &str, assets: &[&str]) -> Release {
    Release {
        tag_name: tag.into(),
        html_url: format!("https://github.com/ThinkFlowLab/openSkydive/releases/tag/{tag}"),
        assets: assets
            .iter()
            .map(|name| Asset {
                name: (*name).into(),
                browser_download_url: format!("https://github.com/ThinkFlowLab/openSkydive/releases/download/{tag}/{name}"),
            })
            .collect(),
    }
}

const ALL: [&str; 3] = ["openSkydive-macOS.dmg", "openSkydive-Windows-setup.exe", "openSkydive-Linux.deb"];

struct Answer(Result<(u16, String), CheckError>);

impl Fetch for Answer {
    fn get(&self, url: &str) -> Result<(u16, String), CheckError> {
        assert_eq!(url, LATEST_RELEASE);
        self.0.clone()
    }
}

fn json(tag: &str) -> String {
    format!(
        r#"{{"tag_name":"{tag}","html_url":"https://github.com/ThinkFlowLab/openSkydive/releases/tag/{tag}","draft":false,
        "assets":[{{"name":"openSkydive-Linux.deb","size":1,
        "browser_download_url":"https://github.com/ThinkFlowLab/openSkydive/releases/download/{tag}/openSkydive-Linux.deb"}}]}}"#
    )
}

#[test]
fn versions_compare_by_number_not_by_text() {
    assert!(v("v0.10.0") > v("v0.9.9"));
    assert!(v("1.0.0") > v("v0.99.99"));
    assert!(v("v0.1.1") > v("0.1.0"));
    assert_eq!(v("v0.1.0"), v("0.1.0"));
}

#[test]
fn only_plain_release_numbers_are_versions() {
    for text in ["", "v", "0.1", "v0.1.0-rc.1", "0.1.0.0", "x1.2.3", "v1.-2.3", "v1.+2.3", "1..3", "latest"] {
        assert_eq!(Version::parse(text), None, "{text}");
    }
}

#[test]
fn each_system_gets_its_own_installer() {
    let newest = release("v0.2.0", &ALL);
    let link = |os| newer(v("0.1.0"), &newest, os).unwrap().unwrap().url;
    assert!(link(Os::MacOs).ends_with("/v0.2.0/openSkydive-macOS.dmg"));
    assert!(link(Os::Windows).ends_with("/v0.2.0/openSkydive-Windows-setup.exe"));
    assert!(link(Os::Linux).ends_with("/v0.2.0/openSkydive-Linux.deb"));
}

#[test]
fn a_release_without_this_systems_installer_links_to_its_page() {
    let newest = release("v0.2.0", &["openSkydive-Linux.deb"]);
    let update = newer(v("0.1.0"), &newest, Os::MacOs).unwrap().unwrap();
    assert_eq!(
        update,
        Update {
            version: "v0.2.0".into(),
            url: "https://github.com/ThinkFlowLab/openSkydive/releases/tag/v0.2.0".into()
        }
    );
}

#[test]
fn the_same_or_an_older_release_is_no_update() {
    assert_eq!(newer(v("0.1.0"), &release("v0.1.0", &ALL), Os::Linux), Ok(None));
    assert_eq!(newer(v("0.2.0"), &release("v0.1.9", &ALL), Os::Linux), Ok(None));
}

#[test]
fn a_tag_that_is_not_a_version_is_an_error() {
    let result = newer(v("0.1.0"), &release("nightly", &ALL), Os::Linux);
    assert!(matches!(result, Err(CheckError::BadReply(_))), "{result:?}");
}

#[test]
fn a_link_outside_github_is_never_offered() {
    let mut newest = release("v0.2.0", &ALL);
    newest.assets[2].browser_download_url = "file:///etc/passwd".into();
    let result = newer(v("0.1.0"), &newest, Os::Linux);
    assert!(matches!(result, Err(CheckError::BadReply(_))), "{result:?}");
}

#[test]
fn the_latest_release_is_read_from_githubs_answer() {
    let update = check(&Answer(Ok((200, json("v0.3.1")))), v("0.1.0"), Os::Linux).unwrap();
    assert_eq!(
        update.map(|u| u.url),
        Some("https://github.com/ThinkFlowLab/openSkydive/releases/download/v0.3.1/openSkydive-Linux.deb".into())
    );
}

#[test]
fn no_release_yet_is_a_404() {
    let result = check(&Answer(Ok((404, r#"{"message":"Not Found"}"#.into()))), v("0.1.0"), Os::MacOs);
    assert_eq!(result, Err(CheckError::NoRelease));
}

#[test]
fn a_rate_limit_or_an_outage_is_an_error() {
    assert_eq!(check(&Answer(Ok((403, String::new()))), v("0.1.0"), Os::MacOs), Err(CheckError::Status(403)));
    let offline = CheckError::Network("timed out".into());
    assert_eq!(check(&Answer(Err(offline.clone())), v("0.1.0"), Os::MacOs), Err(offline));
}

#[test]
fn an_unreadable_answer_is_an_error() {
    let result = check(&Answer(Ok((200, "<html>".into()))), v("0.1.0"), Os::MacOs);
    assert!(matches!(result, Err(CheckError::BadReply(_))), "{result:?}");
}

#[test]
fn a_failure_that_repeats_is_logged_once() {
    let mut failures = Failures::default();
    let offline = Err(CheckError::Network("offline".into()));
    assert_eq!(failures.note(&offline), Some(CheckError::Network("offline".into())));
    assert_eq!(failures.note(&offline), None);
    assert_eq!(failures.note(&Err(CheckError::NoRelease)), Some(CheckError::NoRelease));
    assert_eq!(failures.note(&Ok(None)), None);
    assert_eq!(failures.note(&Err(CheckError::NoRelease)), Some(CheckError::NoRelease));
}

/// Answers in order; dropping the nudge sender after the last one ends the watch.
struct Answers {
    queue: Mutex<VecDeque<Result<(u16, String), CheckError>>>,
    nudge: Mutex<Option<Sender<()>>>,
}

impl Answers {
    fn new(answers: Vec<Result<(u16, String), CheckError>>, nudge: Sender<()>) -> Answers {
        Answers {
            queue: Mutex::new(answers.into()),
            nudge: Mutex::new(Some(nudge)),
        }
    }
}

impl Fetch for Answers {
    fn get(&self, _url: &str) -> Result<(u16, String), CheckError> {
        let mut queue = self.queue.lock().unwrap();
        let answer = queue.pop_front().expect("asked more often than expected");
        if queue.is_empty() {
            self.nudge.lock().unwrap().take();
        }
        answer
    }
}

#[derive(Default)]
struct Recorder {
    switch: RefCell<VecDeque<bool>>,
    shown: RefCell<Vec<Option<String>>>,
    logged: RefCell<Vec<CheckError>>,
}

impl Host for Recorder {
    fn checks_on(&self) -> bool {
        let mut switch = self.switch.borrow_mut();
        match switch.len() {
            1 => switch[0],
            _ => switch.pop_front().unwrap(),
        }
    }
    fn show(&self, update: Option<Update>) {
        self.shown.borrow_mut().push(update.map(|u| u.version));
    }
    fn log(&self, error: &CheckError) {
        self.logged.borrow_mut().push(error.clone());
    }
}

fn recorder(switch: &[bool]) -> Recorder {
    Recorder {
        switch: RefCell::new(switch.iter().copied().collect()),
        ..Recorder::default()
    }
}

fn watched(host: &Recorder, answers: Vec<Result<(u16, String), CheckError>>, nudges: usize) {
    let (nudge, wakes) = mpsc::channel();
    (0..nudges).for_each(|_| nudge.send(()).unwrap());
    let fetch = Answers::new(answers, nudge);
    watch(host, &fetch, v("0.1.0"), Os::Linux, &wakes, Duration::from_millis(1));
}

#[test]
fn the_check_runs_once_a_day() {
    assert_eq!(CHECK_EVERY, Duration::from_secs(24 * 60 * 60));
}

#[test]
fn a_newer_release_is_shown_once_while_it_stays_the_newest() {
    let host = recorder(&[true]);
    watched(&host, vec![Ok((200, json("v0.2.0"))), Ok((200, json("v0.2.0")))], 0);
    assert_eq!(*host.shown.borrow(), vec![Some("v0.2.0".to_string())]);
    assert!(host.logged.borrow().is_empty());
}

#[test]
fn the_check_repeats_after_the_wait_without_a_nudge() {
    let host = recorder(&[true]);
    watched(&host, vec![Ok((200, json("v0.1.0"))), Ok((200, json("v0.2.0")))], 0);
    assert_eq!(*host.shown.borrow(), vec![Some("v0.2.0".to_string())]);
}

#[test]
fn a_failed_check_keeps_the_update_shown_and_is_logged_once() {
    let host = recorder(&[true]);
    let offline = || Err(CheckError::Network("offline".into()));
    watched(&host, vec![Ok((200, json("v0.2.0"))), offline(), offline()], 0);
    assert_eq!(*host.shown.borrow(), vec![Some("v0.2.0".to_string())]);
    assert_eq!(*host.logged.borrow(), vec![CheckError::Network("offline".into())]);
}

#[test]
fn switching_checks_off_hides_the_update_and_asks_nothing() {
    let host = recorder(&[true, false]);
    let (nudge, wakes) = mpsc::channel();
    nudge.send(()).unwrap();
    let fetch = Answers::new(vec![Ok((200, json("v0.2.0")))], nudge.clone());
    drop(nudge);
    watch(&host, &fetch, v("0.1.0"), Os::Linux, &wakes, Duration::from_millis(1));
    assert_eq!(*host.shown.borrow(), vec![Some("v0.2.0".to_string()), None]);
}

#[test]
fn a_changed_switch_wakes_the_watcher_and_an_unchanged_one_does_not() {
    let (nudge, wakes) = mpsc::channel();
    nudge_on_change(&nudge, true, true).unwrap();
    assert!(wakes.try_recv().is_err());
    nudge_on_change(&nudge, false, true).unwrap();
    nudge_on_change(&nudge, true, false).unwrap();
    assert_eq!(wakes.try_iter().count(), 2);
    drop(wakes);
    assert!(nudge_on_change(&nudge, false, true).is_err());
}

#[test]
fn curl_that_cannot_fetch_is_a_network_error() {
    let result = Curl.get("file:///no/such/openskydive/file");
    assert!(matches!(result, Err(CheckError::Network(_))), "{result:?}");
}

#[test]
fn curls_output_splits_into_body_and_status() {
    assert_eq!(split_status("{\"a\":1}\n200"), Some((200, "{\"a\":1}".to_string())));
    assert_eq!(split_status("\n404"), Some((404, String::new())));
    assert_eq!(split_status("no status"), None);
}
