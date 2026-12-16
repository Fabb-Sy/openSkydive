"""The jiuwen agent's own rails. They need openJiuwen and computer-use, so import this module only once they load."""

from computer_use_agent.history import compact_observations, trim_screenshots, trim_tool_text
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
        changed |= trim_tool_text(messages)
        if changed:
            ctx.context.set_messages(messages)
            self.compacted_turns += 1
