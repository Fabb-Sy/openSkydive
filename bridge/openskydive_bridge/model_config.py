"""Which model endpoint to use, worked out from names alone.

Keys are never read here: settings name the variable that holds the key.
"""

from dataclasses import dataclass, replace
from typing import Mapping

DEFAULT_PROVIDER = "openrouter"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
PROVIDER_VARIABLE = "OPENSKYDIVE_PROVIDER"
MODEL_VARIABLE = "OPENSKYDIVE_MODEL"
CUSTOM_BASE_VARIABLE = "OPENSKYDIVE_API_BASE"
CUSTOM_KEY_VARIABLE = "OPENSKYDIVE_API_KEY"
MAX_TOKENS_VARIABLE = "OPENSKYDIVE_MAX_TOKENS"
# Each call's output limit. Unset, OpenRouter reserves the model's maximum against the balance,
# so a small balance fails every call; one step of computer use needs far less.
MAX_OUTPUT_TOKENS = 8192
# Every provider here is reached through its OpenAI-compatible endpoint.
CLIENT_PROVIDER = "OpenAI"

# provider -> (address, variable that holds its key or None when it needs none)
_PROVIDERS: Mapping[str, tuple[str, str | None]] = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "anthropic": ("https://api.anthropic.com/v1/", "ANTHROPIC_API_KEY"),
    "google": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
    "lmstudio": ("http://localhost:1234/v1", None),
}
CUSTOM = "custom"
# Every variable that may hold a model key the bridge is given.
KEY_VARIABLES = (*(key for _, key in _PROVIDERS.values() if key is not None), CUSTOM_KEY_VARIABLE)


class ConfigError(ValueError):
    """The model settings cannot be used as they are."""


class MissingKey(ConfigError):
    """A variable the chosen provider needs is not set."""

    def __init__(self, variable: str, provider: str):
        super().__init__(f"Set {variable} to use the {provider} provider.")
        self.variable = variable


class UnknownProvider(ConfigError):
    def __init__(self, provider: str):
        known = ", ".join([*_PROVIDERS, CUSTOM])
        super().__init__(f"Unknown provider {provider!r}. Choose one of: {known}.")


@dataclass(frozen=True)
class ModelSettings:
    api_base: str
    api_key_env: str | None
    model: str
    client_provider: str = CLIENT_PROVIDER
    max_tokens: int = MAX_OUTPUT_TOKENS


def _is_set(env: Mapping[str, str], variable: str) -> bool:
    return bool((env.get(variable) or "").strip())


def _custom(model: str, env: Mapping[str, str]) -> ModelSettings:
    if not _is_set(env, CUSTOM_BASE_VARIABLE):
        raise MissingKey(CUSTOM_BASE_VARIABLE, CUSTOM)
    key_env = CUSTOM_KEY_VARIABLE if _is_set(env, CUSTOM_KEY_VARIABLE) else None
    return ModelSettings(api_base=env[CUSTOM_BASE_VARIABLE].strip(), api_key_env=key_env, model=model)


def resolve(provider: str, model: str, env: Mapping[str, str]) -> ModelSettings:
    name = provider.strip().lower()
    if name == CUSTOM:
        return _custom(model, env)
    if name not in _PROVIDERS:
        raise UnknownProvider(provider)
    api_base, key_env = _PROVIDERS[name]
    if key_env is not None and not _is_set(env, key_env):
        raise MissingKey(key_env, name)
    return ModelSettings(api_base=api_base, api_key_env=key_env, model=model)


def from_env(env: Mapping[str, str]) -> ModelSettings:
    """Settings chosen by OPENSKYDIVE_PROVIDER and OPENSKYDIVE_MODEL."""
    provider = (env.get(PROVIDER_VARIABLE) or "").strip() or DEFAULT_PROVIDER
    model = (env.get(MODEL_VARIABLE) or "").strip() or DEFAULT_MODEL
    return replace(resolve(provider, model, env), max_tokens=_max_tokens(env))


def _max_tokens(env: Mapping[str, str]) -> int:
    try:
        value = int((env.get(MAX_TOKENS_VARIABLE) or "").strip())
    except ValueError:
        return MAX_OUTPUT_TOKENS
    return value if value > 0 else MAX_OUTPUT_TOKENS
