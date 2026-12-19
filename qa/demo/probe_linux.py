"""Temporary Xvfb probe. The real bridge clicks one real form button on a private Xvfb."""
import json
import os
import re
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

if not os.getenv("DISPLAY") or subprocess.run(
    ["pgrep", "-f", rf"^(/usr/bin/)?Xvfb {re.escape(os.environ['DISPLAY'])} "], stdout=subprocess.DEVNULL
).returncode:
    raise SystemExit("Only run in the isolated Xvfb probe")

import bridge_task as bt
import demo_platform
from computer_use import Computer
from openskydive_bridge.screen_stream import ScreenStream
from tests.jiuwen_stand_ins import ScriptedModel, text_reply, tool_reply


def action(title, code):
    return tool_reply(("computer_use", {"title": title, "code": code}))


with ExitStack() as stack:
    scratch = stack.enter_context(tempfile.TemporaryDirectory())
    demo_platform.install_calc(bt)
    _, page, chrome = bt.prepare("form", scratch)
    stack.callback(page.close)
    stack.callback(chrome.terminate)
    ids = subprocess.check_output(["xdotool", "search", "--sync", "--onlyvisible", "--name",
                                    "Planner test page"], timeout=25).split()
    wid = int(ids[0])
    stream = stack.enter_context(ScreenStream(window_id=wid))
    frame = stream.wait_newer(0, timeout=3)
    assert frame and frame.age_ms() < 600, "no fresh Chrome frame"
    with Computer() as computer:
        apps = computer.list_apps()
        running = [(i, repr(a)) for i, a in enumerate(apps) if "(running)" in repr(a)]
        print("Running apps:", running, flush=True)
        app, = [i for i, name in running if "chrom" in name.lower()]
        tree = computer.app(app).read(view="tree").text
    match = re.search(r"(?:^|\|)\s*(\d+)\s+[^|\n]*?\bBanana\b", tree, re.M)
    print("Banana entries:", [line for line in tree.splitlines() if "Banana" in line])
    assert match, "Banana missing from AT-SPI tree"
    model = ScriptedModel([
        action("List apps", "computer.list_apps()"),
        action("Read the form", f'app = computer.app({app!r}); app.read(view="tree")'),
        action("Choose Banana", f"app.element({match[1]}).click()"),
        text_reply("Done."),
    ])
    stack.callback(model.close)
    os.environ.update(model.env, OPENSKYDIVE_AGENT="jiuwen")
    bridge = bt.Bridge(Path(scratch), "probe")
    stack.callback(bridge.close)
    bridge.send(dict(type="start", task="probe", mode="act", text="Select Banana on the Chrome form."))
    deadline = time.monotonic() + 90
    while True:
        _, line = bridge.q.get(timeout=max(0, deadline - time.monotonic()))
        event = json.loads(line)
        kind = event["type"]
        print(kind, flush=True)
        if reply := bt.answer_for(event, "allow", "probe"):
            bridge.send(reply)
        if kind in bt.ENDINGS or kind == "paused":
            assert kind == "done" and page.state.get("fruit") == "Banana" and not model.replies
            assert stream.latest_seq > frame.seq
            print("PASS: AT-SPI tree, live window stream, jiuwen, form server saw Banana")
            break
