"""The bridge's loop: one command per line in, until the input ends."""

import logging
import os
import threading
from typing import Awaitable, Callable, Protocol

from .protocol import Command, parse_command

log = logging.getLogger(__name__)

# How long the bridge may take to let go once its input has ended, before it ends itself.
CLOSE_SECONDS = 3.0


class CommandHandler(Protocol):
    async def handle(self, command: Command) -> None: ...

    async def close(self) -> None: ...


async def serve(
    read_line: Callable[[], Awaitable[str]],
    session: CommandHandler,
    on_input_end: Callable[[], None] = lambda: None,
) -> None:
    """Hand each command line to the session; an empty read is the end of input.

    The input ends when the app goes away, even when it was ended by force. ``on_input_end`` is called then, before
    the session is closed: a task can fail to let go (on Windows, one ended while it asked for a confirmation went
    on and its close never returned), and the bridge must not outlive the app.
    """
    try:
        while line := await read_line():
            command = parse_command(line)
            if command is None:
                if line.strip():
                    log.warning("Ignored a line that is not a command (%d characters)", len(line))
                continue
            try:
                await session.handle(command)
            except Exception as error:  # noqa: BLE001 - one bad command must not end the bridge
                log.error("Command %s failed: %s", command.type, type(error).__name__)
    finally:
        on_input_end()
        await session.close()


def end_within(seconds: float, exit: Callable[[int], object] = os._exit) -> threading.Timer:
    """End the process unless it has ended by itself within ``seconds``.

    A thread, not a timeout on the event loop: the loop may be the thing that is stuck. Nothing is cleaned up
    then; the driver the bridge started reads the end of its own input and ends too.
    """

    def give_up() -> None:
        log.error("The bridge did not end within %.0f s of its input ending; ending it now", seconds)
        logging.shutdown()
        exit(1)

    timer = threading.Timer(seconds, give_up)
    timer.daemon = True
    timer.start()
    return timer
