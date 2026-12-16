"""An agent assembled here on openJiuwen's DeepAgent, chosen with OPENSKYDIVE_AGENT=jiuwen.

The default agent (``real_agent.RealAgent``) is computer-use's ``ComputerUseAgent``. That agent
always installs ``ComputerUseRail``, whose ``before_model_call`` rewrites earlier tool replies
before every model call (older screenshots dropped, repeated trees and long text cut). A rewrite
in the middle of a task changes what an Anthropic thinking block was signed over and moves the
start of the cached prefix, and callers can add rails but not remove that one.

So this agent assembles the same parts itself: computer-use's toolkit (its ``computer_use`` tool,
one MCP connection to the driver, its system prompt), the model and the authorize rail of the
default agent, and rails of our own. Within a turn the conversation is only appended to; earlier
replies are compacted at most once per turn, before its first model call, when nothing signed in
that turn can be affected.

Nothing here can run without the computer-use library, so it is kept to wiring; the decisions
are in rails that are tested with stand-ins.
"""

import asyncio
import logging
from typing import Any

from .model_config import from_env
from .openjiuwen_shapes import AgentFailed
from .real_agent import NOT_INSTALLED, RealAgent, _authorize_rail, send_openjiuwen_logs_to_root

AGENT_VARIABLE = "OPENSKYDIVE_AGENT"
CHOICE = "jiuwen"
NAME = "openskydive_agent"
DESCRIPTION = "Operates desktop applications for the user through their user interfaces."
# How long a stop waits for the framework to wind its loop down before the cancellation alone ends it.
ABORT_WAIT = 0.5

_LOG = logging.getLogger(__name__)


def chosen(env) -> bool:
    """Whether the bridge's settings choose this agent instead of the default one."""
    return (env.get(AGENT_VARIABLE) or "").strip().lower() == CHOICE


class JiuwenAgent(RealAgent):
    """The default agent's port, model, configuration and authorize rail, around a loop assembled here."""

    def _build(self):
        settings = from_env(self._env)
        try:
            send_openjiuwen_logs_to_root()
            from computer_use_agent.toolkit import ComputerUseToolkit
            from openjiuwen.core.context_engine.schema.config import ContextEngineConfig
            from openjiuwen.core.single_agent import AgentCard
            from openjiuwen.harness import DeepAgent
            from openjiuwen.harness.factory import apply_deep_agent_parts, resolve_deep_agent_parts
        except ModuleNotFoundError as error:
            raise AgentFailed(NOT_INSTALLED) from error
        model = self._model(settings)
        config = self._config()
        toolkit = ComputerUseToolkit(config, on_event=lambda kind, data: self._on_event(kind, data))
        card = AgentCard(name=NAME, description=DESCRIPTION)
        deep = DeepAgent(card)
        options = {
            "card": card,
            "tools": list(toolkit.tools),
            "system_prompt": toolkit.system_prompt,
            "rails": self._rails(toolkit),
            "max_iterations": config.max_iterations,
            "context_engine_config": ContextEngineConfig(context_window_tokens=config.context_window),
            # openJiuwen adds its own prompt sections in Chinese unless told otherwise.
            "language": "en",
            "prompt_mode": "minimal",
            "enable_sys_operation": False,
            "auto_create_workspace": False,
            "enable_read_image_multimodal": True,
            # One driver session: the tools of a reply run one after another, in order.
            "parallel_tool_calls": False,
            "enable_tool_resilience_rail": False,
            "enable_model_anomaly_detection_rail": False,
        }
        apply_deep_agent_parts(deep, resolve_deep_agent_parts(model, **options))
        self._agent = Assembled(deep, toolkit)
        return self._agent

    def _rails(self, toolkit) -> list:
        from .jiuwen_rails import HintRail

        return [_authorize_rail(lambda title, code: self._authorize(title, code)), HintRail(toolkit)]


class Assembled:
    """The DeepAgent and the toolkit it uses, invoked and closed as ``ComputerUseAgent`` is."""

    def __init__(self, deep: Any, toolkit: Any):
        self.deep = deep
        self.toolkit = toolkit

    async def invoke(self, inputs: dict) -> Any:
        # As ComputerUseAgent.invoke: the driver session belongs to this turn while it runs.
        try:
            async with self.toolkit.connection.activity_turn() as turn:
                return await turn.run(self.deep.invoke(inputs))
        except asyncio.CancelledError:
            await self._abort()
            raise

    async def _abort(self) -> None:
        """A stop: tell the framework's loop to end too, not only the task that awaited it."""
        try:
            await asyncio.wait_for(asyncio.shield(self.deep.abort()), ABORT_WAIT)
        except Exception as error:  # noqa: BLE001 - the cancellation already ends the run
            _LOG.info("DeepAgent.abort did not finish: %s", type(error).__name__)

    async def close(self) -> None:
        await self.toolkit.close()
