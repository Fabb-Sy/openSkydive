"""Start the bridge with the anthropic provider's address pointed at the recording proxy (QA only).

  python anthropic_proxy.py --no-confirm        (instead of: python -m openskydive_bridge --no-confirm)

The bridge reaches provider anthropic at a fixed address. For the `default:anthropic` config, run.py sets
QA_ANTHROPIC_BASE to the recording proxy, and this wrapper replaces that one address before the bridge
starts, so the proxy can time each call and read its cache usage. Nothing else of the bridge changes.
"""
import os, runpy, sys


def point_anthropic_at_proxy() -> None:
    base = os.environ.get("QA_ANTHROPIC_BASE")
    if not base:
        return
    from openskydive_bridge import model_config as config
    config._PROVIDERS = {**config._PROVIDERS, "anthropic": (base, config._PROVIDERS["anthropic"][1])}


if __name__ == "__main__":
    point_anthropic_at_proxy()
    sys.argv = ["openskydive_bridge", *sys.argv[1:]]
    runpy.run_module("openskydive_bridge", run_name="__main__", alter_sys=True)
