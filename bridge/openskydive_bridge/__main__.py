"""Entry point: wires stdin and stdout to a session. No behaviour lives here."""

import argparse
import asyncio
import logging
import os
import sys

from . import agent_choice
from .driver import Desktop, Driving
from .fake_agent import DEMO_SCRIPT, DemoDesktop, FakeAgent
from .hands_off import HandsOff, desktop_idle
from .pointer import screen_size
from .protocol import Event, StepAnswer, encode_event, encode_reply
from .server import serve
from .session import Session
from .stdio import claim_stdout

PAUSE_VARIABLE = "OPENSKYDIVE_PAUSE_ON_INPUT"


def _arguments(argv):
    parser = argparse.ArgumentParser(prog="openskydive-bridge", description=__doc__)
    parser.add_argument("--fake", action="store_true", help="Play a demo script instead of using a model.")
    parser.add_argument("--step-delay", type=float, default=1.0, help="Seconds each demo step takes.")
    parser.add_argument("--no-confirm", action="store_true", help="Never ask before risky steps.")
    parser.add_argument("--confirm-all", action="store_true", help="Ask before every step that clicks or types.")
    return parser.parse_args(argv)


def _agent(args):
    if args.fake:
        return FakeAgent(DEMO_SCRIPT, step_delay=args.step_delay)
    return agent_choice.build(os.environ)


def _desktop(args) -> Desktop:
    if args.fake:
        return DemoDesktop(step_delay=args.step_delay)
    from .real_desktop import ComputerUseDesktop

    return ComputerUseDesktop()


def _hands_off(args, agent) -> HandsOff | None:
    """Pause when you use the mouse or keyboard; on unless the app says otherwise, off for the demo.

    An agent that can tell your input from its own brings its own watch; the others share the desktop's idle time.
    """
    if args.fake or os.environ.get(PAUSE_VARIABLE, "1").strip() == "0":
        return None
    own = getattr(agent, "hands_off", None)
    if own is None:
        return HandsOff(desktop_idle())
    own.otherwise(desktop_idle())  # for tasks another agent drives, which the agent's own watch does not see
    return own


async def _read_line() -> str:
    return await asyncio.to_thread(sys.stdin.readline)


async def _run(args) -> None:
    events = claim_stdout()

    def write(event: Event) -> None:
        print(encode_event(event), file=events, flush=True)

    def answer(step: StepAnswer) -> None:
        print(encode_reply(step), file=events, flush=True)

    agent = _agent(args)
    desktop = _desktop(args)
    session = Session(
        agent,
        write,
        confirm=not args.no_confirm,
        confirm_all=args.confirm_all,
        hands_off=_hands_off(args, agent),
        screen=screen_size(),
        driving=Driving(desktop, answer),
    )
    try:
        await serve(_read_line, session)
    finally:
        await agent.close()
        await desktop.close()


def main(argv=None) -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(_run(_arguments(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
