"""Entry point: wires stdin and stdout to a session. No behaviour lives here."""

import argparse
import asyncio
import os
import sys

from .driver import Desktop, Driving
from .fake_agent import DEMO_SCRIPT, DemoDesktop, FakeAgent
from .foreground import desktop_foreground
from .hands_off import HandsOff, desktop_idle
from .pointer import screen_size
from .protocol import Event, StepAnswer, encode_event, encode_reply
from .redact import Redactor, scrub_stderr
from .scope import EveryApp, OneApp, Scope
from .server import CLOSE_SECONDS, end_within, serve
from .session import Session
from .stdio import claim_stdout, stdin_reader

PAUSE_VARIABLE = "OPENSKYDIVE_PAUSE_ON_INPUT"


def _arguments(argv):
    parser = argparse.ArgumentParser(prog="openskydive-bridge", description=__doc__)
    parser.add_argument("--fake", action="store_true", help="Play a demo script instead of using a model.")
    parser.add_argument("--step-delay", type=float, default=1.0, help="Seconds each demo step takes.")
    parser.add_argument("--no-confirm", action="store_true", help="Never ask before risky steps.")
    parser.add_argument("--confirm-all", action="store_true", help="Ask before every step that clicks or types.")
    parser.add_argument("--private-app", metavar="APP", help="Private mode: see and use only this app.")
    return parser.parse_args(argv)


def _scope(args) -> Scope:
    """Private mode with no app picked shares nothing: an empty name matches no app."""
    return EveryApp() if args.private_app is None else OneApp(args.private_app)


class Refused:
    """The agent when OPENSKYDIVE_AGENT names none: each task fails at once with why, which the app shows as the
    task's reason. Stopping the bridge instead left the app only "The agent stopped unexpectedly"."""

    def __init__(self, reason: str):
        self.reason = reason

    async def run(self, query, conversation_id, emit, authorize):
        from .openjiuwen_shapes import AgentFailed

        raise AgentFailed(self.reason)

    async def close(self) -> None:
        return None


def _agent(args):
    if args.fake:
        return FakeAgent(DEMO_SCRIPT, step_delay=args.step_delay)
    from .jiuwen_agent import JiuwenAgent, chosen

    try:
        jiuwen = chosen(os.environ)
    except ValueError as error:
        # A misspelt choice runs no agent, and says so on every task: it does not run the other agent without a word.
        print(f"openSkydive bridge: {error}", file=sys.stderr, flush=True)
        return Refused(str(error))
    if jiuwen:
        return JiuwenAgent(_agent_env(args))
    from .real_agent import RealAgent

    return RealAgent(os.environ)


BRAIN_VARIABLE = "OPENSKYDIVE_BRAIN"


def _agent_env(args):
    """The agent's environment. Private mode never runs the Qwen brain, whatever the environment says: the app
    leaves it out there, and the bridge drops it here as well, so the configured model runs."""
    if args.private_app is None or BRAIN_VARIABLE not in os.environ:
        return os.environ
    return {name: value for name, value in os.environ.items() if name != BRAIN_VARIABLE}


def _task_model(args, env) -> "tuple[str, bool] | None":
    """The model each task asks, for the panel's label: the Qwen brain, or the configured provider/model. None for the
    demo, which asks no model, and for an agent choice that runs none."""
    if args.fake:
        return None
    from . import agent_choice, live_brain, live_qwen, model_config

    try:
        if agent_choice.chosen(env) and live_brain.chosen(env):
            return live_qwen.MODEL, True
    except ValueError:
        return None
    provider = (env.get(model_config.PROVIDER_VARIABLE) or "").strip() or model_config.DEFAULT_PROVIDER
    model = (env.get(model_config.MODEL_VARIABLE) or "").strip() or model_config.DEFAULT_MODEL
    return f"{provider}/{model}", False


def _desktop(args) -> Desktop:
    if args.fake:
        return DemoDesktop(step_delay=args.step_delay)
    from .real_desktop import ComputerUseDesktop

    return ComputerUseDesktop()


def _live_voice(args):
    """Cloud voice, built when the user turns it on: None without a configured provider (the switch then says so), and the
    demo never has it. The key stays in the environment; only the backend reads it, per connection."""
    from . import live_gemini, live_qwen, realtime_backend

    if args.fake:
        return None
    providers = {}
    if live_gemini.available(os.environ):
        providers["gemini"] = lambda: live_gemini.GeminiLive(os.environ)
    if os.environ.get("DASHSCOPE_API_KEY"):
        try:
            live_qwen.endpoint(os.environ)
        except ValueError:
            pass
        else:
            providers["qwen"] = lambda: realtime_backend.create_backend(
                {**os.environ, "OPENSKYDIVE_LIVE_BACKEND": "qwen"})
    if not providers:
        return None
    from pathlib import Path

    from .app_link import mcp_file
    from .live_voice import Ledger, LiveVoice
    from .local_words import default_spotter
    from . import speech_detect
    from .run_log import RunLog, folder

    def build(hands, emit):
        log: list[RunLog] = []

        def mark(event, **fields):  # no run log file until cloud voice does something: off is inert
            if not log:
                log.append(RunLog.start(folder(os.environ)))
            log[0].mark(event, **fields)

        ledger = Ledger(mcp_file(os.environ, sys.platform, Path.home()).parent / "live-voice-spend.jsonl")
        live = LiveVoice(lambda: providers["gemini"](), hands, emit, mark, ledger=ledger,
                         spotter=default_spotter, detector_factory=lambda: speech_detect.default_detector(),
                         require_local=True)
        live.providers = providers
        return live

    return build


def _hands_off(args) -> HandsOff | None:
    """Pause when you use the mouse or keyboard; on unless the app says otherwise, off for the demo."""
    if args.fake or os.environ.get(PAUSE_VARIABLE, "1").strip() == "0":
        return None
    return HandsOff(desktop_idle())


async def _run(args, redactor: Redactor) -> None:
    events = claim_stdout()

    def write(event: Event) -> None:
        print(encode_event(event, redactor.scrub), file=events, flush=True)

    def answer(step: StepAnswer) -> None:
        print(encode_reply(step, redactor.scrub), file=events, flush=True)

    agent = _agent(args)
    desktop = _desktop(args)
    live_voice = _live_voice(args)
    session = Session(
        agent,
        write,
        confirm=not args.no_confirm,
        confirm_all=args.confirm_all,
        hands_off=_hands_off(args),
        screen=screen_size(),
        driving=Driving(desktop, answer),
        scope=_scope(args),
        foreground=None if args.fake else desktop_foreground(),
        on_app_gone=lambda: end_within(CLOSE_SECONDS),
        live_voice=live_voice,
        task_model=_task_model(args, _agent_env(args)),
    )
    if live_voice is not None:
        # A new bridge starts with cloud voice off: the overlay's switch shows what this one says, not the last one.
        write(Event("live_voice", {"on": False, "connected": False, "spent_usd": 0.0, "reason": ""}))
    try:
        await serve(stdin_reader(), session, on_input_end=lambda: end_within(CLOSE_SECONDS))
    finally:
        await agent.close()
        await desktop.close()


def main(argv=None) -> int:
    redactor = Redactor.from_env(os.environ)
    scrub_stderr(redactor)
    asyncio.run(_run(_arguments(argv), redactor))
    return 0


if __name__ == "__main__":
    sys.exit(main())
