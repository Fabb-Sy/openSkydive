//! Helpers shared by the tests that run the built app binary.

use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

/// Writes an executable script at `path` through a child shell, so no handle to it is ever open for
/// writing in this process. Written here, the handle could be carried into a process another test
/// thread forks at that moment, and running the script before that process execs fails on Linux
/// with "Text file busy" (ETXTBSY). The shell and its children have exited when this returns.
pub fn write_script(path: &Path, script: &str) {
    let mut shell = Command::new("/bin/sh")
        .args(["-c", "cat > \"$0\" && chmod 755 \"$0\""])
        .arg(path)
        .stdin(Stdio::piped())
        .spawn()
        .unwrap();
    shell.stdin.take().unwrap().write_all(script.as_bytes()).unwrap();
    assert!(shell.wait().unwrap().success(), "couldn't write {}", path.display());
}
