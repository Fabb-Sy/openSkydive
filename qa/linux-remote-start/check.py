"""Linux check: a task begun through the MCP link on a freshly started app, whose bar has never been shown, starts.

  xvfb-run -a -s "-screen 0 1920x1080x24" dbus-run-session -- sh -c 'openbox & sleep 1; \
      bridge/.venv/bin/python qa/linux-remote-start/check.py --app src-tauri/target/debug/openskydive'

WebKitGTK runs the bar's page only once its window is first shown, so a request the core sent the page before then
was lost and the client waited in vain (NoAnswer). The app starts in demo mode (OPENSKYDIVE_FAKE=1) with its settings
and data in a temporary folder and the MCP link on; no model, no key, no input is sent. Exits 0 when the task begins
within 5 s, as long as the MCP server's client waits (remote_control.ACCEPT_TIMEOUT), and the app is still running,
1 otherwise; it prints how long the answer took. The app's output is left in --out.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from openskydive_bridge.app_link import AppLink, read_endpoint
from openskydive_bridge.remote_control import ACCEPT_TIMEOUT, NoAnswer, RemoteControl

ANSWER_S = ACCEPT_TIMEOUT


def wait_for(what, seconds: float):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.25)
    return False


async def begin(mcp_file: Path) -> tuple[bool, str]:
    remote = RemoteControl(lambda: AppLink.open(read_endpoint(mcp_file)), accept_timeout=ANSWER_S)
    asked = time.monotonic()
    try:
        started = await remote.begin("Linux check: begin before the bar was shown", "act")
        took = time.monotonic() - asked
        await remote.finish("Check done")
        return True, f"a task began through the MCP link on the freshly started app in {took:.2f} s: {started}"
    except NoAnswer:
        return False, f"a task begun through the MCP link on the freshly started app got no answer within {ANSWER_S} s"
    finally:
        await remote.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--app", required=True, help="the built app binary")
    ap.add_argument("--out", default=tempfile.mkdtemp(prefix="linux-remote-start-"), help="where the app's output goes")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="openskydive-home-"))
    (home / "settings.json").write_text(json.dumps({"mcpEnabled": True}))
    mcp_file = home / "mcp.json"
    env = {**os.environ, "OPENSKYDIVE_FAKE": "1", "OPENSKYDIVE_HOME": str(home), "OPENSKYDIVE_MCP_FILE": str(mcp_file),
           "RUST_BACKTRACE": "1"}
    results: list[tuple[bool, str]] = []
    with open(out / "app.log", "wb") as output:
        app = subprocess.Popen([a.app], stdout=output, stderr=subprocess.STDOUT, env=env)
        try:
            linked = wait_for(mcp_file.exists, 60)
            results.append((linked, "the app wrote its MCP link file within 60 s"))
            if linked:
                results.append(asyncio.run(begin(mcp_file)))
            results.append((app.poll() is None, "the app is still running"))
        finally:
            app.terminate()
            try:
                app.wait(timeout=10)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()
    for ok, line in results:
        print(("PASS  " if ok else "FAIL  ") + line)
    print(f"app output: {out / 'app.log'}")
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
