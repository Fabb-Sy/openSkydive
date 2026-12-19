"""Start the bridge with a provider's address pointed at a recording proxy (QA only).

  python anthropic_proxy.py --no-confirm        (instead of: python -m openskydive_bridge --no-confirm)

The bridge reaches provider anthropic at a fixed address. For the `default:anthropic` config, run.py sets
QA_ANTHROPIC_BASE to the recording proxy, and this wrapper replaces that one address before the bridge
starts, so the proxy can time each call and read its cache usage. qa/demo does the same for provider openrouter
with QA_OPENROUTER_BASE (its model_proxy.py), so the bridge builds the request it builds for a person on the default
provider, prompt-cache marks included; provider custom would not mark it. Nothing else of the bridge changes.
"""
import os, runpy, sys


# variable -> the provider whose address it replaces
PROXY_VARIABLES = {"QA_ANTHROPIC_BASE": "anthropic", "QA_OPENROUTER_BASE": "openrouter"}


def wants_proxy(env) -> bool:
    return any(env.get(variable) for variable in PROXY_VARIABLES)


def point_anthropic_at_proxy() -> None:
    """Every provider named by a set variable of PROXY_VARIABLES: its address becomes that variable's value."""
    from openskydive_bridge import model_config as config
    for variable, provider in PROXY_VARIABLES.items():
        base = os.environ.get(variable)
        if base:
            config._PROVIDERS = {**config._PROVIDERS, provider: (base, config._PROVIDERS[provider][1])}


if __name__ == "__main__":
    if os.getenv("DEMO_PRIVATE_XVFB"):
        # The MCP subprocess normally inherits DISPLAY but drops the demo's XDG menu.
        from computer_use_agent import connection
        connection._DESKTOP_ENV += ("XDG_DATA_DIRS", "XDG_DATA_HOME")
    point_anthropic_at_proxy()
    sys.argv = ["openskydive_bridge", *sys.argv[1:]]
    runpy.run_module("openskydive_bridge", run_name="__main__", alter_sys=True)
