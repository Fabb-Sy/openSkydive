"""The jiuwen agent's own rails. They need openJiuwen and computer-use, so import this module only once they load."""

from computer_use_agent.history import compact_observations, compact_screenshots, trim_screenshots, trim_tool_text
from computer_use_agent.rails import ComputerUseRail
from openjiuwen.core.single_agent.rail.base import AgentRail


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


class PictureRail(AgentRail):
    """Before each model call, keeps the newest picture in what the model is given (``voice_screen.LatestPicture``):
    what cloud voice may be shown with a sentence while the task runs. It reads the messages and changes nothing."""

    priority = 1

    def __init__(self, latest):
        super().__init__()
        self._latest = latest

    async def before_invoke(self, ctx):
        self._latest.forget()

    async def before_model_call(self, ctx):
        if ctx.context is None:
            return
        from openjiuwen.core.foundation.llm.model_clients.base_model_client import BaseModelClient

        self._latest.seen(BaseModelClient._convert_messages_to_dict(list(ctx.context.get_messages())))

    async def after_invoke(self, ctx):
        self._latest.forget()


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
