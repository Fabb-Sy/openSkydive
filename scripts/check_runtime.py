"""Exits non-zero unless this Python can run the agent, its native helper and the bridge's MCP server, and
every module of the packages the app runs its own code from imports.

Run it with PYTHONPATH set to the bridge folder being checked.
"""

import importlib
import pkgutil
import sys

from openskydive_bridge.doctor import runtime_problem

# computer_use_native_tools stays out: its build-time tools (distribution, remote_backend, sdk_native) import
# packages the runtime does not carry, and the app loads only computer_use_native_tools.native (doctor.py).
PACKAGES = ("openskydive_bridge", "computer_use_agent", "computer_use_mcp", "computer_use")
# A package's __main__ is its program: importing computer_use_mcp.__main__ starts the MCP server on stdin.
ENTRY_POINT = "__main__"


def import_failures(packages: tuple[str, ...]) -> dict[str, str]:
    """Each module of these packages and their subpackages that does not import, with its error."""
    failures: dict[str, str] = {}
    for package in packages:
        _walk(package, failures)
    return failures


def _walk(name: str, failures: dict[str, str]) -> None:
    try:
        module = importlib.import_module(name)
    # Any error stops the module from loading; it is reported, with its type, not raised.
    except Exception as error:
        failures[name] = f"{type(error).__name__}: {error}"
        return
    # A plain module has no search locations; a package's modules are walked below it.
    folders = module.__spec__.submodule_search_locations if module.__spec__ is not None else None
    for found in pkgutil.iter_modules(folders or [], f"{name}."):
        if found.name.rpartition(".")[2] != ENTRY_POINT:
            _walk(found.name, failures)


def main() -> None:
    # runtime_problem goes first: it sends openJiuwen's logs to the root logger before anything imports it.
    problems = [problem] if (problem := runtime_problem(importlib.import_module)) else []
    problems += [f"{name} does not load: {error}" for name, error in sorted(import_failures(PACKAGES).items())]
    if problems:
        sys.exit("\n".join(problems))
    print(f"The agent runtime is ready: {sys.prefix}")


if __name__ == "__main__":
    main()
