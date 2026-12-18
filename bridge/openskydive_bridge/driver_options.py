"""Whether the installed driver takes the options of patch 0002 (scripts/computer-use-patches).

Setup and the installers apply the patch, but a Windows development setup made before it does not re-run on its
own (SETUP_VERSION is read by start.sh, on macOS and Linux), and a setup that stops after installing the driver
(an editable install) leaves it unpatched. An unpatched driver refuses the options with a TypeError: nothing is
clicked, and the loop ends with an error nobody can read. So the bridge looks first, and without them clicks
the slow way, saying why once.

It reads the driver's source rather than importing it: ``Computer.click`` must take ``observe`` and
``App.read`` must take ``settle`` (computer_use/client/computer.py, the package the agent itself runs).
"""

import ast
import functools
import importlib.util
import logging
from pathlib import Path

_LOG = logging.getLogger(__name__)

UNPATCHED = ("The computer-use driver installed here does not have openSkydive's patches "
             "(scripts/computer-use-patches), so watch_and_click clicks without its quick options, more slowly. "
             "Run the setup again (scripts\\setup-agent.ps1 on Windows).")


def _source() -> Path | None:
    spec = importlib.util.find_spec("computer_use")  # the top-level package: nothing is imported
    if spec is None or not spec.submodule_search_locations:
        return None
    path = Path(next(iter(spec.submodule_search_locations))) / "client" / "computer.py"
    return path if path.is_file() else None


def _takes(tree: ast.Module, cls: str, method: str, name: str) -> bool:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == method:
                    args = item.args
                    return any(a.arg == name for a in (*args.posonlyargs, *args.args, *args.kwonlyargs))
    return False


def takes_options(source: Path | None) -> bool:
    """Whether the driver source at ``source`` has both options."""
    if source is None:
        return False
    try:
        tree = ast.parse(source.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError, UnicodeDecodeError):
        return False
    return _takes(tree, "Computer", "click", "observe") and _takes(tree, "App", "read", "settle")


@functools.cache
def supported() -> bool:
    """Whether the installed driver takes ``click(observe=)`` and ``read(settle=)``; logged once when it does not."""
    try:
        found = takes_options(_source())
    except (ImportError, ValueError):
        found = False
    if not found:
        _LOG.warning(UNPATCHED)
    return found
