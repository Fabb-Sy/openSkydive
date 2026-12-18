"""The bridge's one look at a computer_use call's code before the call is asked about or run.

Every path that runs model-written computer_use code comes through ``check``: the default agent and the jiuwen
agent (``real_agent.screen``, from their authorize rail) and an outside agent's steps (``driver.Driver``). The code
is parsed once, and three checks read that one tree:

- ``own_tool_note``: code that calls one of the agent's own tools (watch_and_click, locate, run_plan) as if it
  were in the SDK (desktop 12-18: the driver failed it in 5 ms with no word on what to do).
- ``outside_note``: code that goes outside what computer_use code may use here. The driver's SDK refuses any
  command once its call has ended (checked on the real driver 12-18: a thread that went on, with or without the
  call's context, got "Tool execution ended. Command dispatch: not sent."), so what could still act after a call
  is code that reaches the system without the SDK: a thread or another program left running, native calls
  (``ctypes``), or a module that sends input itself. So imports are allowed from a short list only, and the ways
  around it (``exec``, ``getattr``, private and frame attributes, a module kept in a variable) are refused, each
  with the line and a fix, so the model can correct the code in one go. This is a check on the code's text, as
  good as the list it keeps; the driver's worker is what would end such code for certain (see the pull request).
- ``code_loop``'s loop check: code that clicks in a loop that reads the screen.

Code that does not parse is left to the driver, which answers it itself.
"""

import ast
from dataclasses import dataclass

from .code_loop import loop_refusal, tree_watches_and_clicks

# Tools of their own that a model wrote as methods inside computer_use code (desktop 12-18:
# computer.app("Google Chrome").watch_and_click(...) failed in the driver in 5 ms and cost a model call).
OWN_TOOLS = ("watch_and_click", "locate", "run_plan")

# The modules computer_use code may import: every import in the qa runs 12-16..12-18 (1163 codes: time 56, re 6,
# PIL 3, io 3) and a few more of the same kind, none of which starts a thread or a program or sends input.
# functools and string are left out (string.Formatter reaches any attribute, review 12-18); add a module when real
# code needs it.
ALLOWED_MODULES = ("time", "re", "json", "math", "io", "PIL", "collections", "itertools", "datetime", "random")
# Where only some of a module may be used: io's open() and FileIO reach files, PIL's ImageShow starts a viewer.
_MODULE_PARTS = {"io": frozenset({"BytesIO", "StringIO"})}

# Built-in names that run text as code, reach any attribute or name by a string, open files, or wait on a console.
_NAMES = {
    "exec": "write the code out directly instead of running it from text",
    "eval": "write the code out directly instead of running it from text",
    "compile": "write the code out directly instead of running it from text",
    "getattr": "write the attribute out, as obj.name",
    "setattr": "assign it written out, as obj.name = value",
    "delattr": "write it out, as del obj.name",
    "globals": "use the variable by its name",
    "locals": "use the variable by its name",
    "vars": "use the variable by its name",
    "open": "files are not open to computer_use code; read what is on the screen with the computer object",
    "breakpoint": "nobody reads the worker's console; print what you need instead",
    "input": "nobody reads the worker's console; print what you need instead",
    "help": "nobody reads the worker's console; print what you need instead",
}
# Attribute names that reach a thread, another program, native code, a module that sends input, a code object or
# a frame (and through a frame any module), whatever object they are read from.
_REACH = frozenset({
    # modules
    "os", "sys", "subprocess", "ctypes", "builtins", "importlib", "threading", "multiprocessing", "concurrent",
    "asyncio", "socket", "signal", "pty", "shutil", "inspect", "gc", "Quartz", "AppKit", "objc", "pyautogui",
    "pynput", "ImageShow",
    # threads and programs, also on an event loop
    "Thread", "Timer", "start_new_thread", "ThreadPoolExecutor", "ProcessPoolExecutor", "Process", "Popen",
    "system", "popen", "fork", "forkpty", "spawnv", "spawnl", "posix_spawn", "execv", "execl", "startfile",
    "run_in_executor", "to_thread", "subprocess_exec", "subprocess_shell", "create_subprocess_exec",
    "create_subprocess_shell", "call_soon_threadsafe", "show",
    # native code
    "CDLL", "cdll", "windll", "WinDLL", "LoadLibrary", "dlopen", "pythonapi",
    # frames and code objects
    "gi_frame", "gi_code", "cr_frame", "cr_code", "ag_frame", "ag_code", "tb_frame", "tb_next", "f_back",
    "f_globals", "f_locals", "f_builtins", "f_code",
})
_REACH_FIX = ("computer_use code may not start threads or other programs, load native code, or reach the system "
              "past the computer object: what it left running would act after the call with nobody checking. Do "
              "the step through the computer object, one computer_use call at a time")
_PRIVATE_FIX = "use the SDK's public methods and attributes; names that start with _ are not open to computer_use code"
_MODULE_VALUE_FIX = "use the module's part directly where it is needed (as {name}.BytesIO(...)); a module cannot be kept in a variable or passed on"


@dataclass(frozen=True)
class _Finding:
    line: int
    what: str
    fix: str

    def said(self) -> str:
        return f"line {self.line}: {self.what}: {self.fix}."


def _allowed(module: str) -> bool:
    return module.split(".")[0] in ALLOWED_MODULES


def _imports(tree: ast.AST, found: list[_Finding]) -> dict[str, str]:
    """The names the code binds to an allowed module, by name: {name: module}; disallowed imports are noted."""
    modules: dict[str, str] = {}
    allowed = ", ".join(ALLOWED_MODULES)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _allowed(alias.name):
                    found.append(_Finding(node.lineno, f"`import {alias.name}` is not allowed",
                                          f"computer_use code can import only {allowed}; remove it"))
                elif alias.asname or "." not in alias.name:
                    modules[alias.asname or alias.name] = alias.name
                else:
                    modules[alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level or not _allowed(module):
                found.append(_Finding(node.lineno, f"`from {'.' * node.level}{module} import ...` is not allowed",
                                      f"computer_use code can import only {allowed}; remove it"))
                continue
            parts = _MODULE_PARTS.get(module)
            for alias in node.names:
                if alias.name == "*" or (parts is not None and alias.name not in parts):
                    found.append(_Finding(node.lineno, f"`from {module} import {alias.name}` is not allowed",
                                          _parts_fix(module)))
                elif alias.name in _REACH or alias.name.startswith("_"):
                    found.append(_Finding(node.lineno, f"`from {module} import {alias.name}` is not allowed",
                                          _REACH_FIX))
                elif module == "PIL" or module.startswith("PIL."):
                    modules[alias.asname or alias.name] = f"{module}.{alias.name}"  # PIL's names are modules
    return modules


def _parts_fix(module: str) -> str:
    return f"from {module} only {', '.join(sorted(_MODULE_PARTS[module]))} can be used"


def outside_note(tree: ast.AST) -> str | None:
    """The note for code that uses what computer_use code may not use here (see the module), else None."""
    found: list[_Finding] = []
    modules = _imports(tree, found)
    bases: set[int] = set()  # module names read as the base of an attribute, which is how a module may be used
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in modules:
                bases.add(id(node.value))
                parts = _MODULE_PARTS.get(modules[node.value.id])
                if parts is not None and node.attr not in parts:
                    found.append(_Finding(node.lineno, f"`{node.value.id}.{node.attr}` is not allowed",
                                          _parts_fix(modules[node.value.id])))
                    continue
            if node.attr.startswith("_"):
                found.append(_Finding(node.lineno, f"the private attribute `{node.attr}` is not allowed", _PRIVATE_FIX))
            elif node.attr in _REACH:
                found.append(_Finding(node.lineno, f"`.{node.attr}` is not allowed", _REACH_FIX))
        elif isinstance(node, ast.Name):
            if node.id in _NAMES:
                found.append(_Finding(node.lineno, f"`{node.id}` is not allowed", _NAMES[node.id]))
            elif node.id.startswith("__"):
                found.append(_Finding(node.lineno, f"the name `{node.id}` is not allowed", _PRIVATE_FIX))
    for node in ast.walk(tree):
        # A module is used as the base of an attribute (io.BytesIO); kept in a variable or passed on, what is
        # done with it cannot be read here.
        if isinstance(node, ast.Name) and node.id in modules and id(node) not in bases \
                and isinstance(node.ctx, ast.Load):
            found.append(_Finding(node.lineno, f"the module `{node.id}` is used as a value",
                                  _MODULE_VALUE_FIX.format(name=node.id)))
    if not found:
        return None
    found = sorted(set(found), key=lambda finding: finding.line)
    shown = found[:8]
    more = f" ({len(found) - len(shown)} more like these.)" if len(found) > len(shown) else ""
    return ("Not run: this code uses what computer_use code may not use here. "
            + " ".join(finding.said() for finding in shown) + more
            + " Change those lines and send the call again.")


def _bound(tree: ast.AST) -> set[str]:
    """Names the code binds itself: functions and classes it defines, imports, assignment targets."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def _root(node: ast.AST) -> str | None:
    """The name an expression starts from: ``computer`` for ``computer.app("X").window(0)``."""
    while True:
        if isinstance(node, ast.Attribute):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, (ast.Subscript, ast.Starred)):
            node = node.value
        elif isinstance(node, ast.Await):
            node = node.value
        else:
            return node.id if isinstance(node, ast.Name) else None


def _sdk_names(tree: ast.AST) -> set[str]:
    """``computer`` and the names the code binds to what it reached from it (``app = computer.app("X")``,
    ``for w in computer.app("X").windows()``), followed until nothing changes."""
    pairs: list[tuple[ast.AST, ast.AST]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            pairs += [(target, node.value) for target in node.targets]
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
            pairs.append((node.target, node.value))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            pairs.append((node.target, node.iter))
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            pairs += [(item.optional_vars, item.context_expr) for item in node.items if item.optional_vars]
    sdk = {"computer"}
    grew = True
    while grew:
        grew = False
        for target, value in pairs:
            if _root(value) in sdk:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name) and name.id not in sdk:
                        sdk.add(name.id)
                        grew = True
    return sdk


def _own_tool_called(tree: ast.AST) -> str | None:
    """The first of OWN_TOOLS that the code calls as if the SDK had it; text in strings does not count.

    Called by name, it is a misuse unless the code binds that name itself (``def locate(...)``). Called as a
    method, it is one when the object comes from ``computer`` (``computer.app("X").watch_and_click(...)``, or
    ``app.locate(...)`` after ``app = computer.app("X")``). A method of any other object (one the code made, an
    earlier call's variable, ``self``) is left to run: the SDK's objects are reached from ``computer``, and an
    object the code cannot trace there is more likely its own (``locate`` is a common name). If it was the SDK's
    after all, the driver fails the call at once, which costs a call, not a check."""
    bound = _bound(tree)
    sdk = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in OWN_TOOLS and func.id not in bound:
            return func.id
        if isinstance(func, ast.Attribute) and func.attr in OWN_TOOLS:
            sdk = _sdk_names(tree) if sdk is None else sdk
            if _root(func.value) in sdk:
                return func.attr
    return None


def own_tool_note(tree: ast.AST) -> str | None:
    """The note for code that calls one of the agent's own tools as if it were in the SDK, else None."""
    name = _own_tool_called(tree)
    if name is None:
        return None
    return (f"Not run: `{name}` is a tool of its own, not part of the computer_use SDK (no computer or App object "
            f"has it). Call the `{name}` tool directly, as its own tool call with its own arguments, not inside "
            f"computer_use code. If `{name}` is not among your tools, it is not offered here: do the step with "
            f"computer_use instead.")


def check(code: str, offers_watch: bool = False) -> str | None:
    """What the model is told in place of running this computer_use code, or None when it may be asked about."""
    try:
        tree = ast.parse(code or "")
    except (SyntaxError, ValueError):
        return None  # the driver answers unreadable code itself
    note = own_tool_note(tree) or outside_note(tree)
    if note is None and tree_watches_and_clicks(tree):
        note = loop_refusal(offers_watch)
    return note
