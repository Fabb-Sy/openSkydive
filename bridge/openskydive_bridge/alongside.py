"""Windows work alongside: allow only direct calls whose SDK route needs no global input."""

import ast
import os
import sys
from dataclasses import replace

WINDOWS = sys.platform == "win32"
ACTIONS = {
    "Invoke.Invoke", "Toggle.Toggle", "SelectionItem.Select", "SelectionItem.AddToSelection",
    "SelectionItem.RemoveFromSelection", "ExpandCollapse.Expand", "ExpandCollapse.Collapse",
    "ScrollItem.ScrollIntoView",
}
PROMPT = """

Work alongside is on. Use only already open windows, one direct expression per step. Start with
print(computer.list_apps()), then computer.app(3).read(view="both") using a running app number.
Do not observe by app name: a name can launch an app. In Private mode skip listing and use only the shared app
with a known window number, e.g. computer.app("Mail").read(window=2), then computer.app("Mail").element(7).
Use only observed element numbers and supported actions, e.g. computer.app(3).element(7).perform_action("Invoke.Invoke").
Other actions are Toggle.Toggle, SelectionItem.Select/AddToSelection/RemoveFromSelection, ExpandCollapse.Expand/Collapse,
ScrollItem.ScrollIntoView and element.scroll("down"). Use element.type_text("text", replace=True) only to replace
a whole field the user wants replaced or fill an empty one. Never overwrite a document to append text.
Never click, focus, launch, paste or send keys. If a step needs that or a background action fails, stop and ask the
user to do that step and tell you when ready. Never try a foreground workaround."""
HANDOFF = ("This step needs your mouse or keyboard: work alongside allows only direct background operations "
           "on open windows. Ask the user to take over this step. Do not retry with clicks or keys.")


def enabled() -> bool:
    return WINDOWS and os.environ.get("OPENSKYDIVE_WORK_ALONGSIDE") == "1"


def configure(config):
    """Use the SDK's own App methods, without saved application subclasses or global fallback."""
    if not enabled():
        return config
    restricted = replace(config, allow_global_input=False)
    mcp = restricted.mcp_config()
    return replace(restricted, mcp=replace(mcp, env={**mcp.env, "COMPUTER_USE_EXPERIENCE_DISABLED": "1"}))


def _reference(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is int and node.value >= 0


def _existing(app: ast.expr, options: dict[str, ast.expr], *, read: bool) -> bool:
    # Windows list_apps publishes running instances. A string selector can start an installed app
    # on read unless pinned to a window. Integer element lookup only resolves an observed snapshot
    # or fails stale_target (computer-use interaction/agent/pipeline.py, element).
    match app:
        case ast.Call(func=ast.Attribute(value=ast.Name(id="computer"), attr="app"), args=args, keywords=kw):
            match args, kw:
                case [ref], [] if _reference(ref):
                    return not options or (options.keys() == {"window"} and _reference(options["window"]))
                case [ast.Constant(value=str())], []:
                    return not read or (options.keys() == {"window"} and _reference(options["window"]))
                case [], [ast.keyword(arg="window_title", value=ast.Constant(value=str()))]:
                    return read and not options
    return False


def allowed(tree: ast.Module, code: str) -> bool:
    # No worker variables, indirect receivers, unpacking, expressions in arguments or extra statements.
    match tree.body:
        case [ast.Expr(value=call)]:
            pass
        case _:
            return False
    match call:
        case ast.Call(func=ast.Name(id="print"), args=[inner], keywords=[]):
            call = inner
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
        return False
    target, method = call.func.value, call.func.attr
    options = {k.arg: k.value for k in call.keywords}
    if len(options) != len(call.keywords) or None in options:
        return False
    if isinstance(target, ast.Name) and target.id == "computer" and method == "list_apps":
        return not call.args and not options
    if method == "read" and not call.args:
        if "allow_foreground" in options:
            foreground = options.pop("allow_foreground")
            if not isinstance(foreground, ast.Constant) or foreground.value is not False:
                return False
        view = options.pop("view", ast.Constant("tree"))
        if not isinstance(view, ast.Constant) or view.value not in ("tree", "both", "image"):
            return False
        if isinstance(target, ast.Name) and target.id == "computer":
            return not options
        if _existing(target, options, read=True):
            return True
    match target:
        case ast.Call(func=ast.Attribute(value=app, attr="element"), args=[ref], keywords=[]):
            if not _reference(ref) or not _existing(app, {}, read=False):
                return False
            # The gate recognises input and looks up labels from the spelling of these two calls.
            # Reject alternate spellings (e.g. hexadecimal IDs) that would hide a risky button.
            receiver = ast.get_source_segment(code, target)
            expression = ast.get_source_segment(code, call)
            if not receiver.endswith(f".element({ref.value})") or not expression.startswith(f"{receiver}.{method}("):
                return False
        case _:
            return False
    # With --no-allow-global-input Windows drops the wheel and keyboard replacement routes.
    # Only native ScrollPattern and full-field object edits remain. Insertion may prepare focus.
    match method, call.args, call.keywords:
        case ("read" | "read_text"), [], []:
            return True
        case "perform_action", [ast.Constant(value=str(action))], []:
            return action in ACTIONS
        case "scroll", [ast.Constant(value=str(direction))], []:
            return direction in ("up", "down", "left", "right")
        case "type_text", [ast.Constant(value=str())], [ast.keyword(arg="replace", value=ast.Constant(value=True))]:
            return True
    return False
