"""The one place the planner talks to a cloud model.

``Model`` is the seam: anything callable as ``model(system, tools, messages) -> Reply``. Two
implementations: :class:`AnthropicModel` (the official SDK, which reads ``ANTHROPIC_API_KEY``) and
:class:`~openskydive.planner.openai_model.OpenAICompatModel` (OpenRouter or any OpenAI-compatible
endpoint). :func:`make_model` picks one from the environment, following the bridge's convention
(``OPENSKYDIVE_PROVIDER``, ``OPENSKYDIVE_MODEL``, ``OPENSKYDIVE_API_BASE``, ``OPENSKYDIVE_API_KEY``).
Only the names of key variables are handled here; a key's value is never read, printed or stored
(the OpenAI-compatible model reads it at call time for its request header).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

DEFAULT_MODEL = "claude-sonnet-5-5"
FAST_MODEL = "claude-haiku-5-5"


@dataclass
class Reply:
    """What the planner needs from one model call.

    ``content`` is the raw assistant content, to be sent back unchanged on a retry.
    ``tool_calls`` is ``[(id, name, input_dict), ...]``; ``text`` any prose the model wrote.
    """

    content: Any
    tool_calls: list[tuple[str, str, dict]]
    text: str = ""
    stop_reason: str = ""
    latency_ms: float = 0.0
    usage: dict[str, int] = field(default_factory=dict)


class Model(Protocol):
    def __call__(self, system: list[dict], tools: list[dict], messages: list[dict]) -> Reply: ...


PROVIDER_VARIABLE = "OPENSKYDIVE_PROVIDER"
MODEL_VARIABLE = "OPENSKYDIVE_MODEL"
CUSTOM_BASE_VARIABLE = "OPENSKYDIVE_API_BASE"
CUSTOM_KEY_VARIABLE = "OPENSKYDIVE_API_KEY"
ANTHROPIC = "anthropic"
CUSTOM = "custom"
# OpenRouter ids of the same models (from https://openrouter.ai/api/v1/models).
OPENROUTER_IDS = {DEFAULT_MODEL: "anthropic/claude-sonnet-5.5", FAST_MODEL: "anthropic/claude-haiku-5.5"}
# provider -> (OpenAI-compatible address, variable naming its key or None), as in the bridge's
# model_config. "anthropic" is the exception: it goes through the official SDK, not this table.
OPENAI_PROVIDERS: Mapping[str, tuple[str, str | None]] = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "google": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
    "lmstudio": ("http://localhost:1234/v1", None),
}


def _set(env: Mapping[str, str], name: str) -> bool:
    return bool((env.get(name) or "").strip())


def provider(env: Mapping[str, str] | None = None) -> str:
    """``OPENSKYDIVE_PROVIDER`` if set; otherwise ``anthropic`` when ``ANTHROPIC_API_KEY`` is set,
    else ``openrouter`` when ``OPENROUTER_API_KEY`` is, else ``custom`` when ``OPENSKYDIVE_API_BASE``
    is, else ``anthropic``. Only whether variables are set is looked at."""
    env = os.environ if env is None else env
    name = (env.get(PROVIDER_VARIABLE) or "").strip().lower()
    if name:
        return name
    if _set(env, "ANTHROPIC_API_KEY"):
        return ANTHROPIC
    if _set(env, "OPENROUTER_API_KEY"):
        return "openrouter"
    if _set(env, CUSTOM_BASE_VARIABLE):
        return CUSTOM
    return ANTHROPIC


def _endpoint(name: str, env: Mapping[str, str]) -> tuple[str, str | None]:
    if name == CUSTOM:
        key = CUSTOM_KEY_VARIABLE if _set(env, CUSTOM_KEY_VARIABLE) else None
        return (env.get(CUSTOM_BASE_VARIABLE) or "").strip(), key
    if name not in OPENAI_PROVIDERS:
        known = ", ".join([ANTHROPIC, *OPENAI_PROVIDERS, CUSTOM])
        raise ValueError(f"Unknown {PROVIDER_VARIABLE} {name!r}. Choose one of: {known}.")
    return OPENAI_PROVIDERS[name]


def needed_variable(env: Mapping[str, str] | None = None) -> str | None:
    """The variable the chosen provider still needs, or None when it is ready."""
    env = os.environ if env is None else env
    name = provider(env)
    if name == ANTHROPIC:
        if _set(env, "ANTHROPIC_API_KEY"):
            return None
        return "ANTHROPIC_API_KEY (or OPENROUTER_API_KEY)" if not _set(env, PROVIDER_VARIABLE) else "ANTHROPIC_API_KEY"
    if name == CUSTOM:
        return None if _set(env, CUSTOM_BASE_VARIABLE) else CUSTOM_BASE_VARIABLE
    try:
        _, key = _endpoint(name, env)
    except ValueError:
        return PROVIDER_VARIABLE
    return None if key is None or _set(env, key) else key


def have_credentials(env: Mapping[str, str] | None = None) -> bool:
    """True when the chosen provider's key variable is set (its value is never looked at)."""
    return needed_variable(env) is None


def model_id(model: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """``OPENSKYDIVE_MODEL`` if set, else ``model`` (an Anthropic id is mapped to OpenRouter's
    id of the same model on OpenRouter), else the provider's default Sonnet."""
    env = os.environ if env is None else env
    if _set(env, MODEL_VARIABLE):
        return env[MODEL_VARIABLE].strip()
    model = model or DEFAULT_MODEL
    return OPENROUTER_IDS.get(model, model) if provider(env) == "openrouter" else model


def endpoint_label(model: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """Who the observation goes to, for the start-up privacy line, e.g. ``OpenRouter (anthropic/...)``."""
    env = os.environ if env is None else env
    name = provider(env)
    where = {ANTHROPIC: "Anthropic", "openrouter": "OpenRouter", "openai": "OpenAI", "google": "Google"}.get(name)
    if where is None:
        try:
            where = _endpoint(name, env)[0] or name
        except ValueError:
            where = name
    return f"{where} ({model_id(model, env)})"


def make_model(model: str | None = None, effort: str | None = "low", env: Mapping[str, str] | None = None,
               **kw) -> "Model":
    """The planner's model as the environment selects it (see :func:`provider`, :func:`model_id`)."""
    env = os.environ if env is None else env
    name, mid = provider(env), model_id(model, env)
    if name == ANTHROPIC:
        return AnthropicModel(mid, effort=effort, **kw)
    from .openai_model import OpenAICompatModel

    base, key = _endpoint(name, env)
    if not base:
        raise ValueError(f"Set {CUSTOM_BASE_VARIABLE} to use the {CUSTOM} provider.")
    return OpenAICompatModel(mid, base, key, effort=effort, cache=(name == "openrouter"),
                             strict=(name != "openrouter"), **kw)


class AnthropicModel:
    """Claude through the official SDK (optional extra ``planner``).

    ``effort`` trades latency for care; the planner makes one small decision per call, so
    ``low`` is the default. Thinking is left to the model's adaptive default.
    """

    def __init__(self, model: str = DEFAULT_MODEL, effort: str | None = "low", max_tokens: int = 2048,
                 timeout: float = 60.0):
        import anthropic  # optional extra "planner"

        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._client = anthropic.Anthropic(timeout=timeout)

    def __call__(self, system: list[dict], tools: list[dict], messages: list[dict]) -> Reply:
        kwargs: dict[str, Any] = dict(
            model=self.model, max_tokens=self.max_tokens, system=system, tools=tools,
            tool_choice={"type": "auto", "disable_parallel_tool_use": True}, messages=messages,
        )
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        t0 = time.perf_counter()
        resp = self._client.messages.create(**kwargs)
        latency = (time.perf_counter() - t0) * 1000
        calls, text = [], []
        for b in resp.content:
            if b.type == "tool_use":
                calls.append((b.id, b.name, dict(b.input) if isinstance(b.input, dict) else b.input))
            elif b.type == "text":
                text.append(b.text)
        u = resp.usage
        usage = {
            "input_tokens": u.input_tokens or 0,
            "output_tokens": u.output_tokens or 0,
            "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
        }
        return Reply(content=[b.model_dump(exclude_none=True) for b in resp.content], tool_calls=calls,
                     text="\n".join(text), stop_reason=resp.stop_reason or "", latency_ms=latency, usage=usage)
