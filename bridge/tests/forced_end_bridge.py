"""The real bridge (``python -m openskydive_bridge --fake``) with an agent that behaves as the jiuwen agent did when the
app was ended by force while it asked for a confirmation (#189): an error out of ``authorize`` is taken as one
refused call, and it goes on to its next model call and its next input.

Each model call and each input is appended to the file named by ``FORCED_END_CALLS`` as ``<kind> <time.time()>``,
flushed at once, so a test can tell whether any came after the app was gone. No model, no screen, no key.
"""

import asyncio
import os
import sys
import time

from openskydive_bridge import __main__ as bridge

CALLS = os.environ["FORCED_END_CALLS"]
# A title the gate always asks about (gate.py: paying is hard to take back).
RISKY = ("Pay the invoice", "app.element(9).click()")


def record(kind: str) -> None:
    with open(CALLS, "a", encoding="utf-8") as calls:
        calls.write(f"{kind} {time.time()}\n")


class KeepsGoing:
    async def run(self, query, conversation_id, on_event, authorize):
        while True:
            record("model")
            try:
                refused = await authorize(*RISKY)
            except Exception:  # noqa: BLE001 - the jiuwen agent's way: one refused call, then on to the next
                refused = "refused"
            if refused is None:
                on_event("tool_call", {"name": "computer_use", "arguments": {"code": RISKY[1], "title": RISKY[0]}})
                record("input")
                on_event("tool_result", {"name": "computer_use", "result": {}})
            await asyncio.sleep(0.05)

    async def close(self) -> None:
        return None


bridge._agent = lambda args: KeepsGoing()

if __name__ == "__main__":
    sys.exit(bridge.main(["--fake", "--step-delay", "0"]))
