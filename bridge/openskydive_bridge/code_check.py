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

# What computer_use code may import, and from each module the members it may use (review 12-18: with only the
# imports checked, a module's own imports were a way out, as ``re.enum.bltns.exec``). A member that is itself a
# module (PIL's Image) has its own entry. The list started from every import in the qa runs 12-16..12-18 (1163
# codes: time.sleep 55, re.findall/search 5, PIL.Image.open 3, io.BytesIO 6) and adds modules of the same kind
# that start no thread or program, send no input and reach no file. functools and string stay out (string's
# Formatter reaches any attribute; decided 12-18); numpy and pathlib are left out too (see the pull request).
# test_code_check.py walks every member listed here for a module, the builtins, or a way to run text or write
# a file, so a module added or a Python or Pillow upgrade that opens one fails there.
MEMBERS: dict[str, frozenset[str]] = {name: frozenset(members.split()) for name, members in {
    "time": "sleep time time_ns monotonic monotonic_ns perf_counter perf_counter_ns process_time strftime strptime "
            "localtime gmtime mktime ctime asctime struct_time timezone altzone daylight tzname",
    "re": "compile search match fullmatch findall finditer sub subn split escape Pattern Match error RegexFlag "
          "A ASCII I IGNORECASE M MULTILINE S DOTALL X VERBOSE U UNICODE NOFLAG",
    "json": "loads dumps load dump JSONDecodeError",
    "math": "acos acosh asin asinh atan atan2 atanh cbrt ceil comb copysign cos cosh degrees dist e erf erfc exp "
            "exp2 expm1 fabs factorial floor fmod frexp fsum gamma gcd hypot inf isclose isfinite isinf isnan isqrt "
            "lcm ldexp lgamma log log10 log1p log2 modf nan nextafter perm pi pow prod radians remainder sin sinh "
            "sqrt sumprod tan tanh tau trunc ulp",
    "io": "BytesIO StringIO",
    "PIL": "Image ImageDraw ImageOps ImageChops ImageFilter ImageStat ImageEnhance ImageColor",
    "PIL.Image": "new open merge blend composite alpha_composite frombytes frombuffer linear_gradient "
                 "radial_gradient Image Resampling Transpose Transform Dither Palette Quantize NEAREST BILINEAR "
                 "BICUBIC LANCZOS BOX HAMMING FLIP_LEFT_RIGHT FLIP_TOP_BOTTOM ROTATE_90 ROTATE_180 ROTATE_270 "
                 "UnidentifiedImageError",
    "PIL.ImageDraw": "Draw ImageDraw",
    "PIL.ImageOps": "autocontrast colorize contain cover crop equalize exif_transpose expand fit flip grayscale "
                    "invert mirror pad posterize scale solarize",
    "PIL.ImageChops": "add add_modulo blend composite constant darker difference duplicate hard_light invert "
                      "lighter logical_and logical_or logical_xor multiply offset overlay screen soft_light "
                      "subtract subtract_modulo",
    "PIL.ImageFilter": "BLUR CONTOUR DETAIL EDGE_ENHANCE EDGE_ENHANCE_MORE EMBOSS FIND_EDGES SHARPEN SMOOTH "
                       "SMOOTH_MORE BoxBlur GaussianBlur Kernel MaxFilter MedianFilter MinFilter ModeFilter "
                       "RankFilter UnsharpMask",
    "PIL.ImageStat": "Stat",
    "PIL.ImageEnhance": "Brightness Contrast Color Sharpness",
    "PIL.ImageColor": "getrgb getcolor",
    "collections": "Counter OrderedDict defaultdict deque namedtuple ChainMap",
    "itertools": "accumulate batched chain combinations combinations_with_replacement compress count cycle "
                 "dropwhile filterfalse groupby islice pairwise permutations product repeat starmap takewhile tee "
                 "zip_longest",
    "datetime": "date datetime time timedelta timezone MINYEAR MAXYEAR UTC",
    "random": "random randint randrange choice choices sample shuffle uniform gauss triangular seed Random",
    "base64": "b64encode b64decode urlsafe_b64encode urlsafe_b64decode standard_b64encode standard_b64decode "
              "b32encode b32decode b16encode b16decode b85encode b85decode a85encode a85decode encodebytes "
              "decodebytes",
    "heapq": "heapify heappop heappush heappushpop heapreplace merge nlargest nsmallest",
    "statistics": "mean fmean geometric_mean harmonic_mean median median_low median_high median_grouped mode "
                  "multimode quantiles pstdev pvariance stdev variance correlation covariance linear_regression "
                  "NormalDist StatisticsError",
    "struct": "pack unpack calcsize iter_unpack unpack_from pack_into Struct error",
    # typing.get_type_hints is left out: it evaluates annotations written as text.
    "typing": "Any Optional Union List Dict Tuple Set FrozenSet Callable Iterable Iterator Sequence Mapping "
              "NamedTuple TypedDict Literal Generator Type TypeVar cast",
    "dataclasses": "dataclass field asdict astuple fields replace is_dataclass FrozenInstanceError",
}.items()}
ALLOWED_MODULES = tuple(name for name in MEMBERS if "." not in name)
# Members that take a file: given an in-memory one only (io.BytesIO), as the code reads and writes no file.
_TAKES_FILE = frozenset({"PIL.Image.open"})
# Names bound to a module or a member by the imports of earlier calls, which later calls use without importing
# again (the worker keeps its names between calls): filled by ``check`` for the callers that pass it.
KNOWN: dict[str, str] = {}

# Built-in names that run text as code, reach any attribute or name by a string, open files, or wait on a console.
_NAMES = {
    "exec": "write the code out directly instead of running it from text",
    "eval": "write the code out directly instead of running it from text",
    "compile": "write the code out directly instead of running it from text",
    "getattr": "write the attribute out, as obj.name, or give its name as a plain string: getattr(obj, \"name\", default)",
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
# Attribute names that reach a thread, another program, native code, a module that sends input, a code object, a
# frame (and through a frame any module) or a file, whatever object they are read from. With the members of each
# module listed above, this is what is left for objects whose kind the check cannot know (an earlier call's value).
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
    # files: Pillow's core image writes one by name
    "save_ppm",
})
# Dunder attributes that are only an object's own operations or plain text: everything else that starts with __
# reaches the object's class, its function's globals or the interpreter.
SAFE_DUNDERS = frozenset(
    f"__{name}__" for name in (
        "init len iter next contains getitem setitem delitem eq ne lt le gt ge hash bool str repr format add sub "
        "mul truediv floordiv mod pow neg pos abs and or xor lshift rshift invert radd rsub rmul rtruediv "
        "rfloordiv rmod rpow iadd isub imul itruediv enter exit call name qualname doc round floor ceil index "
        "int float complex bytes reversed missing post_init"
    ).split())
_NAME_DUNDERS = frozenset({"__name__"})
_REACH_FIX = ("computer_use code may not start threads or other programs, load native code, or reach the system "
              "past the computer object: what it left running would act after the call with nobody checking. Do "
              "the step through the computer object, one computer_use call at a time")
_PRIVATE_FIX = ("use the SDK's public methods and attributes; names that start with _ are open only on objects "
                "of a class this code defines")
_DUNDER_FIX = "call the operation itself (len(x), str(x), x == y); this attribute is not open to computer_use code"
_MODULE_VALUE_FIX = ("use the module's members where they are needed (as {name}.{example}(...)); a module cannot be "
                     "kept in a variable, passed on or returned")
_FILE_FIX = ("computer_use code reads and writes no file: give it an in-memory one, as buf = io.BytesIO() before "
             "{what}(buf, ...) in the same code")


@dataclass(frozen=True)
class _Finding:
    line: int
    what: str
    fix: str

    def said(self) -> str:
        return f"line {self.line}: {self.what}: {self.fix}."


def _members_fix(module: str) -> str:
    members = sorted(MEMBERS[module])
    shown = ", ".join(members[:24]) + (", ..." if len(members) > 24 else "")
    return f"from {module} computer_use code can use only {shown}"


def _imports(tree: ast.AST, found: list[_Finding]) -> dict[str, str]:
    """The names the code's imports bind, each to the dotted name it stands for (a module, or a member of one);
    imports outside ``MEMBERS`` are noted."""
    bound: dict[str, str] = {}
    allowed = ", ".join(ALLOWED_MODULES)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in MEMBERS:
                    found.append(_Finding(node.lineno, f"`import {alias.name}` is not allowed",
                                          f"computer_use code can import only {allowed} (and PIL's Image, "
                                          f"ImageDraw, ImageOps and the like); remove it"))
                elif alias.asname:
                    bound[alias.asname] = alias.name
                else:
                    top = alias.name.split(".")[0]
                    bound[top] = top
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level or module not in MEMBERS:
                found.append(_Finding(node.lineno, f"`from {'.' * node.level}{module} import ...` is not allowed",
                                      f"computer_use code can import only {allowed}; remove it"))
                continue
            for alias in node.names:
                if alias.name not in MEMBERS[module]:
                    found.append(_Finding(node.lineno, f"`from {module} import {alias.name}` is not allowed",
                                          _members_fix(module)))
                else:
                    bound[alias.asname or alias.name] = f"{module}.{alias.name}"
    return bound


class _Reader:
    """What the names in one code stand for: modules and their members (``of``), objects of the code's own
    classes (``own``), and in-memory files (``in_memory``)."""

    def __init__(self, tree: ast.AST, names: dict[str, str]):
        self.names = names
        self.paths: dict[int, str] = {}
        classes = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
        self.own = {"self", "cls"} if classes else set()
        memory: dict[str, bool] = {}
        for node in ast.walk(tree):
            targets: list[tuple[ast.AST, ast.AST]] = []
            if isinstance(node, ast.Assign):
                targets = [(target, node.value) for target in node.targets]
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                targets = [(node.target, node.value)]
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                targets = [(item.optional_vars, item.context_expr) for item in node.items if item.optional_vars]
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension, ast.AugAssign)):
                targets = [(node.target, None)]
            for target, value in targets:
                if isinstance(target, ast.Name):
                    made = value is not None and self._made_in_memory(value)
                    memory[target.id] = memory.get(target.id, True) and made
                    if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                            and value.func.id in classes):
                        self.own.add(target.id)
        self.memory = {name for name, made in memory.items() if made}

    def of(self, node: ast.AST) -> str | None:
        """The dotted name of the module or member ``node`` stands for (``re``, ``PIL.Image``,
        ``PIL.Image.open``), or None."""
        key = id(node)
        if key in self.paths:
            return self.paths[key]
        path = None
        if isinstance(node, ast.Name):
            path = self.names.get(node.id)
        elif isinstance(node, ast.Attribute):
            base = self.of(node.value)
            if base in MEMBERS and node.attr in MEMBERS[base]:
                path = f"{base}.{node.attr}"
        self.paths[key] = path
        return path

    def _made_in_memory(self, value: ast.AST) -> bool:
        return isinstance(value, ast.Call) and self.of(value.func) in ("io.BytesIO", "io.StringIO")

    def in_memory(self, node: ast.AST | None) -> bool:
        return node is not None and (self._made_in_memory(node)
                                     or (isinstance(node, ast.Name) and node.id in self.memory))


def _file_argument(call: ast.Call) -> ast.AST | None:
    if call.args:
        return call.args[0]
    return next((keyword.value for keyword in call.keywords if keyword.arg in ("fp", "file", "filename")), None)


def _plain_getattr(node: ast.Call) -> bool:
    """``getattr(obj, "name")`` or ``getattr(obj, "name", default)`` with a public name written out."""
    if len(node.args) not in (2, 3) or node.keywords:
        return False
    name = node.args[1]
    return (isinstance(name, ast.Constant) and isinstance(name.value, str) and name.value.isidentifier()
            and not name.value.startswith("_") and name.value not in _REACH)


def outside_note(tree: ast.AST, known: dict[str, str] | None = None) -> str | None:
    """The note for code that uses what computer_use code may not use here (see the module), else None. ``known``:
    names earlier calls' imports bound (``KNOWN``); this code's own imports are added to it when nothing is found."""
    found: list[_Finding] = []
    imported = _imports(tree, found)
    reader = _Reader(tree, {**(known or {}), **imported})
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    for node in ast.walk(tree):
        parent = parents.get(id(node))
        path = reader.of(node) if isinstance(node, (ast.Name, ast.Attribute)) else None
        if isinstance(node, ast.Attribute):
            base = reader.of(node.value)
            if base in MEMBERS:
                if node.attr not in MEMBERS[base]:
                    found.append(_Finding(node.lineno, f"`{ast.unparse(node)}` is not allowed", _members_fix(base)))
                    continue
                if not isinstance(node.ctx, ast.Load):
                    found.append(_Finding(node.lineno, f"`{ast.unparse(node)}` is changed",
                                          "a module's members cannot be changed; use a name of your own"))
                    continue
            elif node.attr.startswith("__"):
                if node.attr not in SAFE_DUNDERS:
                    found.append(_Finding(node.lineno, f"the attribute `{node.attr}` is not allowed", _DUNDER_FIX))
            elif node.attr.startswith("_"):
                root = _root(node.value)
                if root not in reader.own:
                    found.append(_Finding(node.lineno, f"the private attribute `{node.attr}` is not allowed",
                                          _PRIVATE_FIX))
            elif node.attr in _REACH:
                found.append(_Finding(node.lineno, f"`.{node.attr}` is not allowed", _REACH_FIX))
            elif node.attr == "save" and not (isinstance(parent, ast.Call) and parent.func is node):
                found.append(_Finding(node.lineno, "`.save` is used as a value", _FILE_FIX.format(what=".save")))
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in _NAMES and not (node.id == "getattr" and isinstance(parent, ast.Call)
                                          and parent.func is node and _plain_getattr(parent)):
                found.append(_Finding(node.lineno, f"`{node.id}` is not allowed", _NAMES[node.id]))
            elif node.id.startswith("__") and node.id not in _NAME_DUNDERS:
                found.append(_Finding(node.lineno, f"the name `{node.id}` is not allowed", _DUNDER_FIX))
        elif isinstance(node, ast.Call):
            callee = reader.of(node.func)
            saves = isinstance(node.func, ast.Attribute) and node.func.attr == "save" and callee is None
            if (callee in _TAKES_FILE or saves) and not reader.in_memory(_file_argument(node)):
                what = ast.unparse(node.func)
                found.append(_Finding(node.lineno, f"`{what}(...)` is given a file that is not in memory",
                                      _FILE_FIX.format(what=what)))
        if path is None or not isinstance(node.ctx, ast.Load):
            continue
        used_as_base = isinstance(parent, ast.Attribute) and parent.value is node
        if path in MEMBERS and not used_as_base:
            # A module is used through its members (io.BytesIO); kept in a variable, passed on or returned, what
            # is done with it cannot be read here.
            example = sorted(MEMBERS[path])[0]
            found.append(_Finding(node.lineno, f"the module `{ast.unparse(node)}` is used as a value",
                                  _MODULE_VALUE_FIX.format(name=ast.unparse(node), example=example)))
        elif path in _TAKES_FILE and not (isinstance(parent, ast.Call) and parent.func is node):
            found.append(_Finding(node.lineno, f"`{ast.unparse(node)}` is used as a value",
                                  _FILE_FIX.format(what=ast.unparse(node))))
    if not found:
        if known is not None:
            known.update(imported)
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


def check(code: str, offers_watch: bool = False, known: dict[str, str] | None = None) -> str | None:
    """What the model is told in place of running this computer_use code, or None when it may be asked about.
    ``known``: the names earlier calls' imports bound in the same worker (pass ``KNOWN``), kept up to date here."""
    try:
        tree = ast.parse(code or "")
    except (SyntaxError, ValueError):
        return None  # the driver answers unreadable code itself
    note = own_tool_note(tree) or outside_note(tree, known)
    if note is None and tree_watches_and_clicks(tree):
        note = loop_refusal(offers_watch)
    return note
