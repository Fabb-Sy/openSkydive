"""Stands in for ``codex app-server`` in tests: the same JSON-RPC lines on stdin and stdout, no model, no network.

What it does is set by the environment:
  STAND_IN_SCRIPT   JSON list of tool calls one turn makes, each {"tool": ..., "arguments": {...}}; or "hang"
                    as an item: wait there until interrupted.
  STAND_IN_LOG      a file: every message received, one JSON line each.
  STAND_IN_SIGNED_OUT=1   account/read answers no account.
  STAND_IN_FAIL     a codexErrorInfo: each turn fails with it.
STAND_IN_STEER_LATE=1  turn/steer is refused, as when the turn has just ended.
Otherwise steering (turn/steer) is taken, and the turn's final message then names the new instruction.
"""

import json
import os
import sys
import threading

LOG = os.environ.get("STAND_IN_LOG")
SCRIPT = json.loads(os.environ.get("STAND_IN_SCRIPT") or "[]")
lock = threading.Lock()
answers: dict[str, dict] = {}
answered = threading.Condition()
interrupted = threading.Event()
steers: list[str] = []


def send(message: dict) -> None:
    with lock:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()


def record(message: dict) -> None:
    if LOG:
        with open(LOG, "a", encoding="utf-8") as log:
            log.write(json.dumps(message) + "\n")


def call_tool(thread: str, turn: str, n: int, step: dict) -> dict | None:
    ident = f"call-{turn}-{n}"
    send({"id": ident, "method": "item/tool/call", "params": {
        "threadId": thread, "turnId": turn, "callId": ident, "tool": step["tool"], "arguments": step.get("arguments", {})}})
    with answered:
        while ident not in answers and not interrupted.is_set():
            answered.wait(0.05)
        return answers.pop(ident, None)


def run_turn(thread: str, turn: str, text: str) -> None:
    def end(status: str, error: dict | None = None) -> None:
        send({"method": "turn/completed", "params": {"threadId": thread, "turn": {"id": turn, "status": status, "error": error}}})

    if os.environ.get("STAND_IN_FAIL"):
        end("failed", {"message": "stand-in failure", "codexErrorInfo": os.environ["STAND_IN_FAIL"]})
        return
    for n, step in enumerate(SCRIPT, 1):
        if step == "hang":
            interrupted.wait()
        if interrupted.is_set():
            end("interrupted")
            return
        call_tool(thread, turn, n, step)
    final = f"Did it: {text}" + (f" (then: {steers[-1]})" if steers else "")
    send({"method": "item/completed", "params": {"threadId": thread, "turnId": turn,
                                                 "item": {"type": "agentMessage", "id": "m1", "text": final}}})
    end("completed")


def main() -> None:
    turns = 0
    for line in sys.stdin:
        message = json.loads(line)
        record(message)
        method, ident, params = message.get("method"), message.get("id"), message.get("params") or {}
        if method is None:  # an answer to one of our tool calls
            with answered:
                answers[ident] = message
                answered.notify_all()
        elif method == "initialize":
            send({"id": ident, "result": {"userAgent": "stand-in/0"}})
        elif method == "account/read":
            account = None if os.environ.get("STAND_IN_SIGNED_OUT") else {"type": "chatgpt", "planType": "plus",
                                                                           "email": "someone@example.invalid"}
            send({"id": ident, "result": {"account": account, "requiresOpenaiAuth": True}})
        elif method == "account/rateLimits/read":
            send({"id": ident, "result": {"rateLimits": {"primary": {"usedPercent": 100, "windowDurationMins": 300,
                                                                     "resetsAt": 4102444800}}}})
        elif method == "thread/start":
            send({"id": ident, "result": {"thread": {"id": "thread-1"}, "model": "stand-in"}})
        elif method == "turn/start":
            turns += 1
            turn = f"turn-{turns}"
            interrupted.clear()
            send({"id": ident, "result": {"turn": {"id": turn, "status": "inProgress"}}})
            text = " ".join(part.get("text", "") for part in params.get("input", []))
            threading.Thread(target=run_turn, args=(params["threadId"], turn, text), daemon=True).start()
        elif method == "turn/interrupt":
            interrupted.set()
            send({"id": ident, "result": {}})
        elif method == "turn/steer" and os.environ.get("STAND_IN_STEER_LATE"):
            send({"id": ident, "error": {"code": -32600, "message": "no turn in progress"}})
        elif method == "turn/steer":
            steers.append(" ".join(part.get("text", "") for part in params.get("input", [])))
            send({"id": ident, "result": {"turnId": params.get("expectedTurnId")}})
        elif ident is not None:
            send({"id": ident, "error": {"code": -32601, "message": f"stand-in has no {method}"}})


if __name__ == "__main__":
    main()
