//! An app opened from the Dock or Explorer does not see variables set in a shell profile.
//! The key variable is looked up in the login shell once, when it is not already set.

use std::collections::HashMap;
use std::io::Read;
use std::process::{Command, Stdio};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

pub const MARKER: &str = "__OPENSKYDIVE_VALUE__";

/// The value a shell printed after the marker, ignoring anything its profile printed before.
pub fn value_after_marker(output: &str) -> Option<String> {
    let (_, value) = output.rsplit_once(MARKER)?;
    let value = value.trim_end_matches(['\r', '\n']);
    (!value.is_empty()).then(|| value.to_string())
}

pub fn is_variable_name(name: &str) -> bool {
    let mut chars = name.chars();
    chars.next().is_some_and(|c| c.is_ascii_alphabetic() || c == '_')
        && chars.all(|c| c.is_ascii_alphanumeric() || c == '_')
}

/// How long a login shell may take to start before it is given up on.
pub const SHELL_TIMEOUT: Duration = Duration::from_secs(4);

/// What the login shell said about each variable, asked at most once per run of the app.
#[derive(Default)]
pub struct ShellCache {
    seen: Mutex<HashMap<String, Option<String>>>,
}

impl ShellCache {
    pub fn get(&self, name: &str, fetch: &dyn Fn(&str) -> Option<String>) -> Option<String> {
        if let Some(known) = self.seen.lock().unwrap().get(name) {
            return known.clone();
        }
        let value = fetch(name);
        self.seen.lock().unwrap().insert(name.to_string(), value.clone());
        value
    }
}

static CACHE: OnceLock<ShellCache> = OnceLock::new();

/// The variable from the environment, or else from the person's login shell.
pub fn lookup(name: &str) -> Option<String> {
    if let Ok(value) = std::env::var(name) {
        if !value.is_empty() {
            return Some(value);
        }
    }
    CACHE.get_or_init(ShellCache::default).get(name, &from_login_shell)
}

/// Runs a program and returns what it printed, or `None` if it fails or outlives the timeout.
pub fn run_with_timeout(program: &str, args: &[&str], timeout: Duration) -> Option<String> {
    let mut command = Command::new(program);
    command.args(args);
    output_within(command, timeout)
}

/// Runs `command` and returns what it printed, or `None` if it fails or outlives the timeout.
pub fn output_within(mut command: Command, timeout: Duration) -> Option<String> {
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let mut stdout = child.stdout.take()?;
    let reader = std::thread::spawn(move || {
        let mut text = String::new();
        let _ = stdout.read_to_string(&mut text);
        text
    });
    let deadline = Instant::now() + timeout;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => return reader.join().ok(),
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(20)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return None;
            }
        }
    }
}

#[cfg(unix)]
fn from_login_shell(name: &str) -> Option<String> {
    if !is_variable_name(name) {
        return None;
    }
    let shell = std::env::var("SHELL").unwrap_or_else(|_| "/bin/zsh".into());
    let script = format!("printf '%s%s' '{MARKER}' \"${name}\"");
    value_after_marker(&run_with_timeout(&shell, &["-ilc", &script], SHELL_TIMEOUT)?)
}

#[cfg(not(unix))]
fn from_login_shell(_name: &str) -> Option<String> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_the_value_after_the_marker() {
        assert_eq!(
            value_after_marker("motd noise\n__OPENSKYDIVE_VALUE__abc123"),
            Some("abc123".into())
        );
    }

    #[test]
    fn trims_a_trailing_line_break() {
        assert_eq!(value_after_marker("__OPENSKYDIVE_VALUE__abc\n"), Some("abc".into()));
    }

    #[test]
    fn an_empty_value_is_none() {
        assert_eq!(value_after_marker("__OPENSKYDIVE_VALUE__"), None);
    }

    #[test]
    fn output_without_the_marker_is_none() {
        assert_eq!(value_after_marker("zsh: command not found"), None);
    }

    #[test]
    fn asks_the_shell_once_per_variable() {
        let calls = std::cell::Cell::new(0);
        let cache = ShellCache::default();
        let fetch = |_: &str| {
            calls.set(calls.get() + 1);
            Some("value".to_string())
        };
        assert_eq!(cache.get("OPENROUTER_API_KEY", &fetch), Some("value".into()));
        assert_eq!(cache.get("OPENROUTER_API_KEY", &fetch), Some("value".into()));
        assert_eq!(calls.get(), 1);
    }

    #[test]
    fn remembers_that_a_variable_is_missing() {
        let calls = std::cell::Cell::new(0);
        let cache = ShellCache::default();
        let fetch = |_: &str| {
            calls.set(calls.get() + 1);
            None
        };
        cache.get("X", &fetch);
        cache.get("X", &fetch);
        assert_eq!(calls.get(), 1);
    }

    #[cfg(unix)]
    #[test]
    fn gives_up_on_a_shell_that_takes_too_long() {
        let started = std::time::Instant::now();
        let output = run_with_timeout("/bin/sh", &["-c", "sleep 5"], std::time::Duration::from_millis(200));
        assert_eq!(output, None);
        assert!(started.elapsed() < std::time::Duration::from_secs(2));
    }

    #[cfg(unix)]
    #[test]
    fn returns_what_a_quick_shell_printed() {
        let output = run_with_timeout("/bin/sh", &["-c", "printf hi"], std::time::Duration::from_secs(5));
        assert_eq!(output.as_deref(), Some("hi"));
    }

    #[test]
    fn only_variable_names_are_put_into_the_shell_command() {
        assert!(is_variable_name("OPENROUTER_API_KEY"));
        assert!(!is_variable_name("X; rm -rf ~"));
        assert!(!is_variable_name(""));
        assert!(!is_variable_name("1ABC"));
    }
}
