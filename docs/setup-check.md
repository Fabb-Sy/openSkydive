[← openSkydive](../README.md)

# Check your setup

`--doctor` prints one line per thing the agent needs, marked `ok`, `missing` or `warn`, then a numbered list
of fixes. It checks the macOS permissions for the agent's helper (Accessibility and Screen Recording), the
Linux desktop session (X11 or Wayland), the model chosen in Settings → Models, whether that model's key is in
the keychain or the environment, and whether the agent runtime loads. It prints the names of keys and where it
found them, never the keys. It exits with 0 when the agent has everything it needs, and with 1 otherwise.

Add `--ping` to send the chosen model one short request as well. The request uses a few tokens on your model
account, so the check sends it only when asked.

| Installed from | Command |
| --- | --- |
| macOS disk image | `/Applications/openSkydive.app/Contents/MacOS/openskydive --doctor` |
| Windows setup `.exe` | `& "$env:LOCALAPPDATA\openSkydive\openskydive.exe" --doctor \| Out-Host` in PowerShell |
| Linux `.deb` | `/usr/bin/openskydive --doctor` |
| A checkout (`scripts/start.sh`) | `cargo run --manifest-path src-tauri/Cargo.toml --quiet -- --doctor` |

On Windows the app has no console window of its own. The `| Out-Host` pipe makes PowerShell wait for the
check and print what it says.
