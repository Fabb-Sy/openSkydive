"""The jiuwen agent's own rails. They need openJiuwen and computer-use, so import this module only once they load."""

import json

from computer_use_agent.history import compact_observations, compact_screenshots, trim_screenshots, trim_tool_text
from computer_use_agent.rails import ComputerUseRail
from openjiuwen.core.single_agent.rail.base import AgentRail

from .code_loop import BATCH_HINT, batches_input


class HintRail(AgentRail):
    """computer-use's guidance after each ``computer_use`` call, with history compacted only between turns.

    ``ComputerUseRail`` does two things: after a call it appends hints to that call's own reply
    (a still frame, the same failure again) and remembers the trees it saw; before every model
    call it rewrites earlier replies. The first only adds to the newest message and is kept, by
    passing the framework's events on to a ``ComputerUseRail``. The second is not passed on.
    Instead, the same compactions run once, before a turn's first model call: the turn's own
    messages are not signed yet, and the cached prefix changes at most once a turn.
    """

    def __init__(self, toolkit):
        super().__init__()
        self._hints = ComputerUseRail(toolkit)
        self._turn_begins = False
        self.compacted_turns = 0

    async def before_invoke(self, ctx):
        self._turn_begins = True
        await self._hints.before_invoke(ctx)

    async def after_tool_call(self, ctx):
        await self._hints.after_tool_call(ctx)
        _hint_run_plan(ctx)

    async def before_model_call(self, ctx):
        if not self._turn_begins or ctx.context is None:
            return
        self._turn_begins = False
        messages = list(ctx.context.get_messages())
        changed = compact_observations(messages)
        changed |= trim_screenshots(messages)
        # ComputerUseRail remembers each screenshot it saw (with its data URL) and forgets one only
        # in its own compaction, which is not passed on: run it here, as ComputerUseRail does.
        if self._hints._image_scopes:
            self._hints._image_scopes, images = compact_screenshots(messages, self._hints._image_scopes)
            changed |= images
        changed |= trim_tool_text(messages)
        if changed:
            ctx.context.set_messages(messages)
            self.compacted_turns += 1


def _hint_run_plan(ctx) -> None:
    """After a computer_use call whose code sent two or more clicks or keys to one app, a note to use run_plan next
    time. Only words added to the call's reply: the code ran as written, through every check (gate, scope, pause,
    the person's hands), and nothing is held back or rewritten. Not after a call that was refused or held back
    (the authorize rail's ``_skip_tool``, or a reply that starts "Not run", as other refusals do) or stopped (a pause, a stop, the time limit), whose code did not finish."""
    inputs = getattr(ctx, "inputs", None)
    if getattr(inputs, "tool_name", None) != "computer_use" or (getattr(ctx, "extra", None) or {}).get("_skip_tool"):
        return
    message = getattr(inputs, "tool_msg", None)
    if message is None or not isinstance(message.content, str) or message.content.startswith(("Not run", "Stopped")):
        return
    args = getattr(inputs, "tool_args", None)
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return
    code = args.get("code") if isinstance(args, dict) else None
    if isinstance(code, str) and batches_input(code):
        message.content += "\n\n" + BATCH_HINT


class TimingRail(AgentRail):
    """Each model call and tool call of a run, timed into the run log; names and times only, no content.

    It runs after the other rails (lowest priority) so that a model call's time is the call's own,
    not the compaction before it.
    """

    priority = 0

    def __init__(self, log):
        super().__init__()
        self._log = log  # the run's RunLog, looked up at each call
        self._model_calls = 0
        self._model_started = 0.0
        self._tool_started = 0.0

    async def before_invoke(self, ctx):
        self._model_calls = 0

    async def before_model_call(self, ctx):
        log = self._log()
        self._model_calls += 1
        self._model_started = log.now()
        log.mark("model_call_started", n=self._model_calls)

    async def after_model_call(self, ctx):
        log = self._log()
        log.mark("model_call_ended", n=self._model_calls, ms=log.ms_since(self._model_started))

    async def before_tool_call(self, ctx):
        self._tool_started = self._log().now()

    async def after_tool_call(self, ctx):
        log = self._log()
        name = getattr(ctx.inputs, "tool_name", "") or ""
        log.mark("tool_call", name=name, ms=log.ms_since(self._tool_started),
                 skipped=bool(ctx.extra.get("_skip_tool")))


class SteeringRail(AgentRail):
    """Gives ``Steering`` the invoke's steering queue while the invoke runs, and tells it of each model call."""

    priority = 100

    def __init__(self, steering):
        super().__init__()
        self._steering = steering

    async def before_invoke(self, ctx):
        self._steering.bind(ctx.steering_queue)

    async def before_model_call(self, ctx):
        self._steering.model_call()

    async def after_invoke(self, ctx):
        self._steering.unbind()
