//! `openSkydive --mcp [args]` runs the bridge's MCP server on this process's stdio instead of the app,
//! so other agents get one stable command in every installed app and in a checkout.

use std::ffi::OsString;
use std::path::Path;
use std::process::ExitStatus;

use crate::backend::{hand_over, Invocation};

const FLAG: &str = "--mcp";

/// The arguments meant for the MCP server when the command line starts with `--mcp`, or the first one that is not Unicode.
pub fn arguments(command_line: &[OsString]) -> Option<Result<Vec<String>, OsString>> {
    after_flag(FLAG, command_line)
}

/// The arguments after `flag` when the command line starts with it, or the first one that is not Unicode.
pub fn after_flag(flag: &str, command_line: &[OsString]) -> Option<Result<Vec<String>, OsString>> {
    match command_line {
        [first, rest @ ..] if first == flag => Some(rest.iter().map(|argument| argument.clone().into_string()).collect()),
        _ => None,
    }
}

/// Runs the MCP server that lives in `bridge_dir` and returns the exit code this process should end with.
pub fn serve(bridge_dir: &Path, arguments: &[String]) -> i32 {
    let invocation = Invocation::mcp_server(bridge_dir, arguments, cfg!(windows));
    match hand_over(&invocation) {
        Ok(status) => exit_code(status),
        Err(error) => {
            eprintln!("openSkydive {FLAG}: could not start {}: {error}", invocation.program.display());
            1
        }
    }
}

/// The server's own exit code, or a failure when a signal ended it.
fn exit_code(status: ExitStatus) -> i32 {
    status.code().unwrap_or(1)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn line(words: &[&str]) -> Vec<OsString> {
        words.iter().map(OsString::from).collect()
    }

    fn strings(words: &[&str]) -> Vec<String> {
        words.iter().map(|word| word.to_string()).collect()
    }

    #[test]
    fn the_flag_alone_asks_for_the_mcp_server_with_no_arguments() {
        assert_eq!(arguments(&line(&["--mcp"])), Some(Ok(vec![])));
    }

    #[test]
    fn what_follows_the_flag_goes_to_the_mcp_server() {
        let command_line = line(&["--mcp", "--tools", "drive"]);
        assert_eq!(arguments(&command_line), Some(Ok(strings(&["--tools", "drive"]))));
    }

    #[cfg(unix)]
    #[test]
    fn an_argument_that_is_not_unicode_is_named() {
        use std::os::unix::ffi::OsStringExt;
        let bad = OsString::from_vec(b"--tools=\xff".to_vec());
        let command_line = vec![OsString::from("--mcp"), bad.clone()];
        assert_eq!(arguments(&command_line), Some(Err(bad)));
    }

    #[cfg(unix)]
    #[test]
    fn an_app_argument_that_is_not_unicode_starts_the_app() {
        use std::os::unix::ffi::OsStringExt;
        assert_eq!(arguments(&[OsString::from_vec(b"\xff".to_vec())]), None);
    }

    #[test]
    fn without_the_flag_first_the_app_starts() {
        assert_eq!(arguments(&[]), None);
        assert_eq!(arguments(&line(&["--tools", "--mcp"])), None);
    }

    #[cfg(unix)]
    #[test]
    fn the_servers_exit_code_is_kept_and_a_signal_counts_as_a_failure() {
        use std::os::unix::process::ExitStatusExt;
        assert_eq!(exit_code(ExitStatus::from_raw(7 << 8)), 7);
        assert_eq!(exit_code(ExitStatus::from_raw(libc::SIGKILL)), 1);
    }

    #[test]
    fn a_missing_python_ends_with_a_failure_code() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(serve(dir.path(), &[]), 1);
    }
}
