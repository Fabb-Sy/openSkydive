import pytest

from openskydive_bridge.scope import EveryApp, OneApp

MAIL = OneApp("Mail")

KEPT_TO_MAIL = [
    'mail = computer.app("Mail")\nprint(mail.read())',
    "computer.app('Mail').element(3).click()",
    'mail = computer.app("Mail")\nmail.read(view="image")',
    "mail.element(2).click()\nprint(mail.read())",
    "for row in mail.read().splitlines()[:3]:\n    print(row)",
    "mail.click(ClickOption(button='left', count=2), at=(10, 20))",
    'print("_".join(["a", "b"]))',
    "for _ in range(3):\n    print(mail.read())",
    "def first(rows):\n    return rows[0]\nprint(first(mail.read().splitlines()))",
    "try:\n    mail.element(9).click()\nexcept ComputerUseError as error:\n    print(error)",
    "print(len(sorted({1: 2})), isinstance(mail, str), [n for n in range(3)])",
    "match mail.read():\n    case \"\":\n        print(\"empty\")",
]

REFUSED_BY_MAIL = {
    "whole-desktop read": "print(computer.read())",
    "whole-desktop image": 'computer.read(view="image")',
    "another app": 'computer.app("Safari").read()',
    "another app by bundle id": 'computer.app("com.apple.Safari").read()',
    "an app by reference": "computer.app(3).read()",
    "a window by title": 'computer.app(window_title="Inbox").read()',
    "an app chosen at run time": 'name = "Mail"\ncomputer.app(name).read()',
    "the app list": "print(computer.list_apps())",
    "window titles": 'computer.list_windows(app_name="Safari")',
    "a click anywhere on screen": "computer.click(at=(100, 200))",
    "typing into whatever has focus": 'computer.type_text("hello")',
    "a desktop point": "computer.point((10, 20))",
    "the computer under another name": "c = computer\nc.read()",
    "the computer passed along": "print(computer)",
    "an import": "import computer_use\ncomputer_use.Computer().read()",
    "a from-import": "from computer_use import Computer\nComputer().read()",
    "a hidden attribute": "mail._controller.run(None)",
    "a hidden name": "__builtins__['__import__']('os')",
    "getattr": 'getattr(computer, "read")()',
    "eval": 'eval("computer.read()")',
    "exec": 'exec("computer.read()")',
    "globals": 'globals()["computer"].read()',
    "a pattern that reads a hidden attribute": "match mail:\n    case object(_controller=c):\n        c.run(None)",
    "code that does not parse": "computer.app('Mail'",
    "a generator's globals": 'g = (x for x in [0])\ng.gi_frame.f_globals["computer"].read()',
    "a generator's builtins": 'g = (x for x in [0])\ng.gi_frame.f_builtins["eval"]("1")',
    "a coroutine's globals": 'async def f():\n    pass\nf().cr_frame.f_globals["computer"].read()',
    "an async generator's frame": "async def f():\n    yield 1\nf().ag_frame.f_back",
    "a pattern that reads a generator's frame": "match (x for x in [0]):\n    case object(gi_frame=frame):\n        pass",
    "a class pattern by position": (
        'M = type("M", (type,), {"__instancecheck__": lambda c, i: True})\n'
        'G = M("G", (), {"__match_args__": ("__globals__",)})\n'
        "match (lambda: 0):\n    case G(g):\n        g[\"computer\"].read()"
    ),
    "a class pattern of a builtin": "match mail:\n    case str(text):\n        print(text)",
    "type": "print(type(mail))",
    "object": "object()",
    "super": "super()",
    "vars": "print(vars(mail))",
    "a class statement": "class G:\n    pass",
    "a format string that walks attributes": 'print("{0.gi_frame}".format(mail))',
    "format_map": 'print("{a}".format_map(mail))',
    "a keyword that names a hidden attribute": "dict(__getattr__=print)",
    "a function with a hidden name": "def __eq__(a, b):\n    return True",
    "an argument with a hidden name": "f = lambda _a: 1",
    "a frame's locals": "g = (x for x in [0])\nframe = g.gi_frame\nframe.f_locals",
    "a traceback's frame": "try:\n    1 / 0\nexcept ZeroDivisionError as error:\n    trace = error.with_traceback(None)\n    trace.tb_frame",
}


@pytest.mark.parametrize("code", KEPT_TO_MAIL)
def test_code_that_keeps_to_the_shared_app_may_run(code):
    assert MAIL.refusal(code) is None


@pytest.mark.parametrize("code", REFUSED_BY_MAIL.values(), ids=REFUSED_BY_MAIL.keys())
def test_code_that_could_reach_beyond_the_shared_app_is_refused(code):
    assert MAIL.refusal(code) is not None


def test_with_no_app_picked_nothing_that_touches_the_desktop_may_run():
    assert OneApp("").refusal('computer.app("").read()') is not None
    assert OneApp("").refusal('computer.app("Mail").read()') is not None


@pytest.mark.parametrize("code", ["print(computer.read())", 'computer.app("Safari").read()', "import os"])
def test_every_app_refuses_nothing(code):
    assert EveryApp().refusal(code) is None


def test_the_model_is_told_which_app_it_may_use_before_the_request():
    told = MAIL.instructions("Reply to Dana")
    assert told.endswith("\n\nReply to Dana")
    assert 'computer.app("Mail")' in told


def test_every_app_passes_the_request_on_unchanged():
    assert EveryApp().instructions("Reply to Dana") == "Reply to Dana"


def test_a_refusal_names_the_shared_app():
    assert '"Mail"' in MAIL.refusal("computer.read()")
