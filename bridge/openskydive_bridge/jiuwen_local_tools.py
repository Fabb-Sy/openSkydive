"""The jiuwen agent's tools that use the local model, wrapped as openJiuwen tools.

They need openJiuwen, so import this module only once it loads. What each does is in its own
module (``locate``), which is tested without it.

``local_tools`` is what the agent adds: nothing at all (no tool, no prompt text) when this
machine has no local model backend, so the agent then asks the model exactly as without them.
"""

import logging
from typing import Any, Callable, Mapping

from openjiuwen.core.foundation.tool import Tool, ToolCard
from openjiuwen.core.foundation.tool.schema import ToolOutput

from .locate import PROMPT_SECTION, TOOL, TOOL_DESCRIPTION, TOOL_SCHEMA, Found, Locate, min_score, point_binder
from .locate_model import Unavailable, choose, preload
from .point_check import text_checker
from .window_frames import DeliveredFrames

log = logging.getLogger(__name__)


class LocateTool(Tool):
    def __init__(self, locate: Locate, record: Callable[[Found], None] = lambda found: None):
        super().__init__(
            ToolCard(id=f"openskydive.{TOOL}", name=TOOL, description=TOOL_DESCRIPTION, idempotent=True,
                     input_params=TOOL_SCHEMA)
        )
        self._locate = locate
        self._record = record

    async def invoke(self, inputs, **kwargs):
        found = await self._locate(inputs)
        self._record(found)
        return ToolOutput(success=found.point is not None, data={"content": found.text},
                          error=None if found.point is not None else found.text)

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)

    def render_for_llm(self, output):
        return output.data["content"]


def local_tools(env: Mapping[str, str], call: Callable[[str, dict], Any], authorize,
                record: Callable[[str, dict], None]) -> tuple[list, str]:
    """The local-model tools this machine can offer, and the prompt text that goes with them.

    ``call`` reaches the agent's one driver connection; ``authorize`` is the bridge's answer for a call.
    """
    backend = choose(env)
    if isinstance(backend, Unavailable):
        log.info("locate is not offered: %s", backend.reason)
        return [], ""
    preload(env, backend)
    frames = DeliveredFrames(call, authorize)
    locate = Locate(frames, backend, min_score=min_score(env), bind=point_binder(call, authorize),
                    check=text_checker(call, authorize))
    tool = LocateTool(locate, lambda found: record(TOOL, found.record))
    return [tool], PROMPT_SECTION
