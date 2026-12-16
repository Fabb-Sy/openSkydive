from openskydive_bridge.openjiuwen_shapes import Call
from openskydive_bridge.real_agent import UNREADABLE, screen
from openskydive_bridge.scope import OneApp

UNCLOSED = '{"title": "Read Notes", "code": "print(computer.list_apps())"'


async def asks(into):
    async def authorize(title, code):
        into.append((title, code))
        return None if code == 'computer.app("Mail").read()' else OneApp("Mail").refusal(code)

    return authorize


async def test_arguments_that_cannot_be_read_are_refused_without_asking():
    asked = []
    assert await screen(UNCLOSED, await asks(asked)) == UNREADABLE
    assert asked == []


async def test_an_allowed_call_runs_as_the_arguments_that_were_checked():
    asked = []
    text = '{"title": "Read Mail", "code": "computer.app(\\"Mail\\").read()"}'
    call = await screen(text, await asks(asked))
    assert isinstance(call, Call) and call.arguments == {"title": "Read Mail", "code": 'computer.app("Mail").read()'}
    assert asked == [("Read Mail", 'computer.app("Mail").read()')]


async def test_a_refused_call_gives_the_note_for_the_model():
    note = await screen({"title": "Look", "code": "computer.read()"}, await asks([]))
    assert note == OneApp("Mail").refusal("computer.read()")
