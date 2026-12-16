"""Which apps the agent may see and use: every app, or in Private mode only the one the user shares."""

import ast
import json
from dataclasses import dataclass
from typing import Sequence

from . import app_notes
from .app_notes import AppNotes

COMPUTER = "computer"
# Builtins that reach code, globals or attributes the check cannot read in the text.
_OPAQUE = frozenset(
    {"eval", "exec", "compile", "getattr", "setattr", "delattr", "globals", "locals", "vars", "breakpoint", "open"}
)
# Generator, coroutine, frame and traceback attributes lead to frames, whose globals include computer.
_FRAME_PREFIXES = ("gi_", "cr_", "ag_", "f_", "tb_")
_RULE = (
    "Private mode is on: only the app {app} is shared with you. Get it with computer.app({app}), written exactly "
    "so, and do everything through that handle. Any other use of computer is refused, including desktop "
    "screenshots, other apps and the app list. Imports and names that start with an underscore are refused too."
)
_REFUSAL = "Not run: Private mode shares only {app}. Use computer.app({app}) and nothing else on the screen."


@dataclass(frozen=True)
class EveryApp:
    """The agent may see and use any app and the whole desktop."""

    def refusal(self, code: str) -> str | None:
        return None

    def instructions(self, request: str) -> str:
        return request

    def notes_for(self, notes: AppNotes, request: str, front_app: str) -> dict[str, Sequence[str]]:
        return app_notes.notes_for(notes, request, front_app)


@dataclass(frozen=True)
class OneApp:
    """Private mode: only code that provably stays in this app may run.

    A check of the code text before it runs. It refuses what it cannot read, but it is not a sandbox.
    """

    name: str

    def refusal(self, code: str) -> str | None:
        """Why this code may not run, or None when it keeps to the app."""
        return None if self._keeps_to_app(code) else _REFUSAL.format(app=json.dumps(self.name))

    def instructions(self, request: str) -> str:
        return _RULE.format(app=json.dumps(self.name)) + "\n\n" + request

    def notes_for(self, notes: AppNotes, request: str, front_app: str) -> dict[str, Sequence[str]]:
        """Only the shared app's notes: the agent works in no other app, whatever is in front."""
        return {app: texts for app, texts in notes.items() if texts and app.casefold() == self.name.casefold()}

    def _keeps_to_app(self, code: str) -> bool:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return False
        bound = {id(node.func.value) for node in ast.walk(tree) if self._binds_app(node)}
        return not any(_reaches_out(node, bound) for node in ast.walk(tree))

    def _binds_app(self, node: ast.AST) -> bool:
        """Whether this is computer.app("<the shared app>"), the one use of computer allowed."""
        match node:
            case ast.Call(
                func=ast.Attribute(value=ast.Name(id="computer"), attr="app"),
                args=[ast.Constant(value=str(name))],
                keywords=[],
            ):
                return name == self.name and name != ""
        return False


def _reaches_out(node: ast.AST, bound: set[int]) -> bool:
    """Whether this one node could reach something other than the shared app."""
    match node:
        case ast.Import() | ast.ImportFrom():
            return True
        case ast.Name(id=name):
            return name.startswith("_") or name in _OPAQUE or (name == COMPUTER and id(node) not in bound)
        case ast.Attribute(attr=attr):
            return _unreadable(attr)
        case ast.MatchClass(kwd_attrs=attrs):
            return any(_unreadable(attr) for attr in attrs)
    return False


def _unreadable(attr: str) -> bool:
    return attr.startswith(("_", *_FRAME_PREFIXES))


Scope = EveryApp | OneApp
