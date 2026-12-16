"""The fast openSkydive agent (agent/openskydive, macOS only) behind the AgentPort.

That agent plans a few steps in one model call, carries them out on a screen stream and blocks its
thread while it does. Here it runs on a thread of its own; its events and its question before each
step are carried to the bridge's event loop, in the order the bridge expects:

* The agent reports a step before it asks whether the step may run. The bridge shows a step only
  once it may run, so the report is held back until the answer is yes.
* A step that fails is ordinary for this agent (it looks again and plans again), so it is passed
  on as a finished call, not as the failure that would end the run. A run that cannot go on ends
  with an error instead.
* A click located from pixels names its spot in screen points, in a comment pointer.py reads.

The agent has its own stop for the user's mouse and Esc. Under the bridge that tap only reports
(`Agent(on_user_input=...)`): pausing, resuming, confirming and stopping all belong to the session
(see `Touches`). In Dry run and Guide the agent plans once and reports every step without running
any (`Agent.preview`); each is put to the session, which shows it as planned or guided.

One agent object lives as long as the bridge, so the click model is loaded once.

The planner's model is the overlay's. The agent's planner picks its endpoint from the same
variables the bridge reads (OPENSKYDIVE_PROVIDER, OPENSKYDIVE_MODEL, OPENSKYDIVE_API_BASE and the
provider's own key variable), in this same process, so nothing is handed over but two names: the
provider and the model the bridge settled on, in case the variables left them to a default. The
key is read by the planner alone, when it calls the model. An older agent without that choice
(`takes_endpoint`) talks to Anthropic and needs ANTHROPIC_API_KEY.

The click model's weights (4.5 GB) are neither shipped nor fetched by a run: a run without them
fails and names the command that downloads them (GET_WEIGHTS).
"""

import asyncio
import concurrent.futures
import dataclasses
import importlib.util
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .agent_port import Authorize, OnEvent
from . import model_config
from .hands_off import ACTIVE_WITHIN, HandsOff
from .openjiuwen_shapes import PLAIN_ANSWER, PLAIN_FAILURE, AgentFailed
from .preamble import mode_preamble
from .protocol import MODES

CONTINUE = "continue"  # the agent's word for: this input changes nothing for you

log = logging.getLogger(__name__)

PACKAGE = "openskydive"
KEY_VARIABLE = "ANTHROPIC_API_KEY"
APP_VARIABLE = "OPENSKYDIVE_FAST_APP"
OVERLAY_PID_VARIABLE = "OPENSKYDIVE_OVERLAY_PID"
ENGINE_VARIABLE = "OPENSKYDIVE_FAST_ENGINE"  # gui-actor-mlx or gui-actor; unset, the agent picks
MLX_ENGINE = "gui-actor-mlx"
NOT_INSTALLED = "The fast agent is not installed"
NO_KEY = f"Set {KEY_VARIABLE} to use the fast agent."
WEIGHTS = "microsoft/GUI-Actor-2B-Qwen2-VL"
GET_WEIGHTS = f'hf download {WEIGHTS} --include "*.json" "*.safetensors" "*.txt"'
NO_WEIGHTS = f"The click model is not downloaded yet. Run this once in a terminal: {GET_WEIGHTS}"
RECAP = 'Earlier in this task you were asked: "{request}". It ended with: "{summary}". Carry on from there.'
# The bridge decides when a run has waited too long (Stop, Esc Esc); a pause or a question may
# last as long as the user likes, so the agent's own limits are set out of the way.
NO_LIMIT = 24 * 3600.0
LET_GO = 10.0  # how long a stop waits for the agent's thread; a model call in flight cannot be cut short
APP_FOLDERS = ("/Applications", "/System/Applications", "/System/Applications/Utilities", "~/Applications")

def split_mode(query: str) -> tuple[str, str]:
    """The mode and the bare request of a query the session prefixed with a mode preamble."""
    for mode in MODES:
        head = mode_preamble(mode) + "\n\n"
        if query.startswith(head):
            return mode, query[len(head):]
    return "act", query


def installed() -> bool:
    return importlib.util.find_spec(PACKAGE) is not None


def installed_apps() -> list[str]:
    """Names of the applications on this Mac, without `.app`."""
    names = set()
    for folder in APP_FOLDERS:
        try:
            names.update(entry[:-4] for entry in os.listdir(os.path.expanduser(folder)) if entry.endswith(".app"))
        except OSError:
            continue
    return sorted(names)


def named_app(task: str, apps: Iterable[str]) -> str | None:
    """The application the request names first, spelled as the app is; the longer name wins a tie."""
    found = []
    for name in apps:
        match = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", task)
        if match:
            found.append((match.start(), -len(name), name))
    return min(found)[2] if found else None


def weights_folder(env: Mapping[str, str]) -> Path:
    """Where the Hugging Face tools keep the click model: their cache, wherever the user put it."""
    if (env.get("HF_HUB_CACHE") or "").strip():
        hub = Path(env["HF_HUB_CACHE"].strip())
    else:
        hub = Path((env.get("HF_HOME") or "").strip() or Path.home() / ".cache" / "huggingface") / "hub"
    return hub.expanduser() / ("models--" + WEIGHTS.replace("/", "--"))


def weights_present(env: Mapping[str, str]) -> bool:
    return any(found.exists() for found in weights_folder(env).glob("snapshots/*/model.safetensors"))


def takes_endpoint() -> bool:
    """Whether the installed agent's planner follows the overlay's provider settings."""
    try:
        from openskydive.planner import model
    except ModuleNotFoundError:
        return False
    return hasattr(model, "make_model")


def planner_options(env: Mapping[str, str], endpoint: bool) -> dict[str, Any]:
    """The provider and model for the agent's planner; AgentFailed says what to set when it cannot work."""
    problem = planner_problem(env, endpoint)
    if problem:
        raise AgentFailed(problem)
    if not endpoint:
        return {}
    provider = (env.get(model_config.PROVIDER_VARIABLE) or "").strip().lower() or model_config.DEFAULT_PROVIDER
    return {"provider": provider, "model": model_config.from_env(env).model}


def planner_problem(env: Mapping[str, str], endpoint: bool) -> str | None:
    """Why the planner cannot work with these settings, or None when it can."""
    if not endpoint:
        return None if (env.get(KEY_VARIABLE) or "").strip() else NO_KEY
    try:
        model_config.from_env(env)
    except model_config.ConfigError as error:
        return str(error)
    return None


def overlay_pids(env: Mapping[str, str], parent: Callable[[], int] = os.getppid) -> tuple[int, ...]:
    """The overlay's process, whose always-on-top windows must not count as covering the app.

    The app starts the bridge, so it is the bridge's parent unless the variable names another
    process; 0 names none.
    """
    named = (env.get(OVERLAY_PID_VARIABLE) or "").strip()
    pid = int(named) if named.isdigit() else parent()
    return (pid,) if pid > 1 else ()


def engine_note(engine: Any, forced: str) -> str:
    """Which click model a run will use and why, for the log.

    The agent picks MLX on Apple silicon when mlx-vlm is installed (the `models` extra installs it
    on macOS) and PyTorch otherwise; both read the same weights, so neither needs its own download.
    """
    if forced:
        return f"Click model: {engine} ({ENGINE_VARIABLE} asks for it)"
    if engine == MLX_ENGINE:
        return f"Click model: {engine} (MLX, the faster engine on Apple silicon)"
    return f"Click model: {engine} (PyTorch; the faster MLX engine needs Apple silicon and the mlx-vlm package)"


class Touches(HandsOff):
    """Whether you are using the mouse, as the fast agent's event tap reports it.

    The tap tells your input from the agent's by the process that posted it, so nothing has to be
    guessed from timing: the agent's own clicks never count, and yours count even between two of
    its clicks. It reports the mouse and Esc; other keys are not yours to lose a run over.

    The tap runs only while the fast agent does (`tapping`). A task some other agent drives through
    this bridge is watched the ordinary way, by the desktop's idle time (`otherwise`).
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        super().__init__(None, clock)
        self._touched: float | None = None
        self.tapping = False

    def otherwise(self, idle: Callable[[], float | None] | None) -> None:
        """How to tell that you are active while the tap is not running."""
        self._idle = idle

    def touched(self, event: Any = None) -> None:
        """Called from the tap's thread for each input that is yours."""
        self._touched = self._clock()

    def acting(self) -> None:
        if not self.tapping:  # the tap already knows the agent's input from yours
            super().acting()

    def acted(self) -> None:
        if not self.tapping:
            super().acted()

    def user_active(self) -> bool:
        if not self.tapping:
            return super().user_active()
        touched = self._touched
        return touched is not None and touched > self._ignore_until and self._clock() - touched < ACTIVE_WITHIN


def _say(*parts: Any, **_: Any) -> None:
    log.info("%s", " ".join(str(part) for part in parts).strip())


def _build(**options: Any):
    try:
        from openskydive.agent import Agent
    except ModuleNotFoundError:
        Agent = None
    if Agent is None:  # raised out here so that the plain reason is the only one in the error's chain
        raise AgentFailed(NOT_INSTALLED)
    provider = options.pop("provider", None)
    if provider:  # the planner reads its provider from the environment; left unset it would guess from the keys
        os.environ[model_config.PROVIDER_VARIABLE] = provider
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # the weights are the user's to download, never a run's
    known = {field.name for field in dataclasses.fields(Agent)}
    return Agent(**{name: value for name, value in options.items() if name in known})


def _with_spot(code: str, call: Mapping[str, Any]) -> str:
    """The code, followed by where on screen it acts when the agent located that from pixels."""
    action = call.get("action")
    point = call.get("point") or (action.get("point") if isinstance(action, Mapping) else None)
    if not isinstance(point, (tuple, list)) or len(point) != 2:
        return code
    return f"{code}  # screen point ({point[0]:.0f}, {point[1]:.0f})"


class _Relay:
    """Carries one run's events and questions from the agent's thread to the bridge's loop."""

    def __init__(self, loop: asyncio.AbstractEventLoop, on_event: OnEvent, authorize: Authorize):
        self._loop = loop
        self._on_event = on_event
        self._authorize = authorize
        self._call: Mapping[str, Any] = {}
        self._refused = False
        self._asking: concurrent.futures.Future | None = None
        self._closed = False

    def close(self) -> None:
        """The run is over for the bridge: say nothing more and let a waiting question go."""
        self._closed = True
        asking = self._asking
        if asking is not None:
            asking.cancel()

    def event(self, kind: str, data: Mapping[str, Any]) -> None:
        if kind == "tool_call":
            self._call = data  # shown by authorize, once the step may run
            return
        if kind == "tool_error":
            if self._refused:  # the agent's echo of a step the bridge refused and has already shown
                self._refused = False
                return
            kind, data = "tool_result", {"name": data.get("name"), "result": {"error": data.get("error")}}
        self._send(kind, dict(data))

    def preview(self, kind: str, data: Mapping[str, Any]) -> None:
        """A step the agent planned and will not run: the session decides how it is shown."""
        if kind != "tool_call":
            return
        arguments = data.get("arguments") or {}
        self._call = data
        if self.authorize(str(arguments.get("title") or ""), str(arguments.get("code") or "")):
            self._send("tool_result", {"name": data.get("name"), "result": "previewed, not run"})

    def authorize(self, title: str, code: str) -> bool:
        call, self._call = self._call, {}
        code = _with_spot(code, call)
        allowed = False
        if not self._closed:
            self._asking = asyncio.run_coroutine_threadsafe(self._ask(title, code, call), self._loop)
            try:
                allowed = self._asking.result()
            except (concurrent.futures.CancelledError, asyncio.CancelledError):
                allowed = False
            finally:
                self._asking = None
        self._refused = not allowed
        return allowed

    async def _ask(self, title: str, code: str, call: Mapping[str, Any]) -> bool:
        if not await self._authorize(title, code) or self._closed:
            return False
        self._on_event("tool_call", {"name": call.get("name"), "arguments": {"code": code, "title": title}})
        return True

    def _send(self, kind: str, data: dict[str, Any]) -> None:
        def deliver() -> None:
            if not self._closed:
                self._on_event(kind, data)

        try:
            self._loop.call_soon_threadsafe(deliver)
        except RuntimeError:  # the loop has gone: the bridge is ending
            pass


class FastAgent:
    """One agent for the life of the bridge, one run at a time on one thread; `hands_off` is what the session should watch."""

    def __init__(
        self,
        env: Mapping[str, str],
        build: Callable[..., Any] = _build,
        apps: Callable[[], Iterable[str]] = installed_apps,
        endpoint: Callable[[], bool] = takes_endpoint,
        weights: Callable[[Mapping[str, str]], bool] = weights_present,
    ):
        self._env = env
        self._weights = weights
        self._endpoint = endpoint
        self._build = build
        self._apps = apps
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fast-agent")
        self._agent: Any = None
        self._history: dict[str, tuple[str, str]] = {}
        self.hands_off = Touches()

    async def run(self, query: str, conversation_id: str, on_event: OnEvent, authorize: Authorize) -> str:
        planner = planner_options(self._env, self._endpoint())
        mode, request = split_mode(query)
        if self._agent is None and not self._weights(self._env):
            raise AgentFailed(NO_WEIGHTS)
        if self._agent is None:
            self._agent = self._build(**self._options(), **planner)
            log.info("%s", engine_note(getattr(self._agent, "engine", "unknown"), self._forced_engine()))
        agent = self._agent
        agent.app = (self._env.get(APP_VARIABLE) or "").strip() or named_app(request, self._apps())
        log.info("Fast agent: %s", f"acting in {agent.app}" if agent.app else "acting in the app in front")
        loop = asyncio.get_running_loop()
        relay = _Relay(loop, on_event, authorize)
        task = self._task(request, conversation_id)
        self.hands_off.tapping = True
        work = loop.run_in_executor(self._thread, self._work, agent, mode, task, relay)
        work.add_done_callback(lambda done: done.cancelled() or done.exception())
        try:
            text = await asyncio.shield(work)
        except asyncio.CancelledError:
            relay.close()
            agent.stop("external", "stopped from the overlay")
            await asyncio.wait({work}, timeout=LET_GO)
            raise
        finally:
            relay.close()
            self.hands_off.tapping = False
        answer = _answer(agent, text) if mode == "act" else (str(text).strip() or PLAIN_ANSWER)
        self._history[conversation_id] = (request, answer)
        return answer

    async def close(self) -> None:
        """Stop a run in flight and let the agent go, and with it the click model it kept loaded."""
        agent, self._agent = self._agent, None
        if agent is not None:
            agent.stop("external", "the bridge is closing")
        self._thread.shutdown(wait=False)

    def _forced_engine(self) -> str:
        return (self._env.get(ENGINE_VARIABLE) or "").strip()

    def _options(self) -> dict[str, Any]:
        forced = self._forced_engine()
        return {
            **({"engine": forced} if forced else {}),
            "ignore_window_pids": overlay_pids(self._env),
            "on_user_input": self._touched,
            "time_limit_s": NO_LIMIT,
            "confirm_timeout_s": NO_LIMIT,
            "out": Path.home() / "Library" / "Caches" / "openskydive" / "task-runs",
            "log": _say,
        }

    def _touched(self, event: Any) -> str:
        """The agent's tap saw your input: note it and let the agent carry on; the session pauses it."""
        self.hands_off.touched(event)
        return CONTINUE

    def _task(self, request: str, conversation_id: str) -> str:
        """The request as the planner should read it: what came before, then the request."""
        if conversation_id not in self._history:
            return request
        earlier, summary = self._history[conversation_id]
        return RECAP.format(request=earlier, summary=summary) + "\n\n" + request

    def _work(self, agent: Any, mode: str, task: str, relay: _Relay) -> str:
        try:
            if mode == "act":
                return agent.run(task, on_event=relay.event, authorize=relay.authorize)
            return agent.preview(task, on_event=relay.preview)
        except ModuleNotFoundError as error:
            missing = error.name
        raise AgentFailed(f"{NOT_INSTALLED}: {missing} is missing")


def _answer(agent: Any, text: Any) -> str:
    """The agent's final text; a run that ended any other way than done or a question is a failure."""
    said = text.strip() if isinstance(text, str) else ""
    status = getattr(getattr(agent, "result", None), "status", "done")
    if status in ("done", "ask"):
        return said or PLAIN_ANSWER
    raise AgentFailed(said or PLAIN_FAILURE)
