import json
from pathlib import Path

import pytest

from openskydive_bridge.fake_agent import FakeAgent
from openskydive_bridge.protocol import parse_command
from openskydive_bridge.scope import EveryApp, OneApp

from .test_session import SEND, Overlay, acting

MAIL = {"Mail": ["Sign emails with 'Best, Sam'"]}
FIXTURES = (Path(__file__).parents[2] / "protocol" / "fixtures.jsonl").read_text().splitlines()


class Listening:
    """An agent that keeps each request it is given and then plays its script."""

    def __init__(self, *script):
        self.queries = []
        self._agent = FakeAgent(script)

    async def run(self, query, conversation_id, on_event, authorize):
        self.queries.append(query)
        return await self._agent.run(query, conversation_id, on_event, authorize)

    async def close(self):
        """Nothing to let go of."""


async def asked(text, **fields):
    return await asked_in(EveryApp(), text, **fields)


async def asked_in(scope, text, **fields):
    agent = Listening()
    overlay = Overlay(agent, scope=scope)
    await overlay.send("start", task="t1", text=text, mode="act", **fields)
    await overlay.until("done")
    return agent.queries[-1]


async def test_the_notes_of_an_app_named_in_the_request_reach_the_agent():
    query = await asked("Reply to Mara in Mail", notes=MAIL)
    assert "Sign emails with 'Best, Sam'" in query
    assert query.startswith(acting("")) and query.endswith("Reply to Mara in Mail")


async def test_the_notes_of_the_app_in_front_reach_the_agent_when_the_request_names_no_app():
    query = await asked("Reply to this one", notes=MAIL, front_app="Mail")
    assert "Sign emails with 'Best, Sam'" in query


async def test_notes_of_an_app_the_task_is_not_in_stay_on_this_computer():
    notes = {**MAIL, "Slack": ["Use a thread"]}
    query = await asked("Reply to Mara in Mail", notes=notes, front_app="Finder")
    assert "Best, Sam" in query and "Use a thread" not in query


@pytest.mark.parametrize("text", ["reply in MAIL", "Mail: reply to Mara", "open mail."])
async def test_an_app_is_named_in_any_case_as_a_whole_word(text):
    assert "Best, Sam" in await asked(text, notes=MAIL)


async def test_a_word_that_only_contains_the_app_name_does_not_name_it():
    assert "Best, Sam" not in await asked("Find the email from Mara", notes=MAIL)


async def test_without_notes_the_request_is_unchanged():
    assert await asked("Reply to Mara in Mail") == acting("Reply to Mara in Mail")
    assert await asked("Reply to Mara in Mail", notes={}, front_app="Mail") == acting("Reply to Mara in Mail")


async def test_a_follow_up_brings_the_notes_of_the_app_it_names():
    agent = Listening()
    overlay = Overlay(agent)
    await overlay.start()
    await overlay.until("done")
    await overlay.send("follow_up", task="t1", text="Now email it with Mail", notes=MAIL)
    await overlay.until("done", 2)
    assert "Best, Sam" in agent.queries[-1]


async def test_the_model_is_told_a_note_holds_only_in_its_app_and_changes_no_confirmation():
    query = await asked("Reply in Mail", notes=MAIL)
    assert "only while you work in that app" in query
    assert "never change how you title a step" in query


async def test_a_note_that_says_never_ask_does_not_stop_a_send_from_asking():
    overlay = Overlay(Listening(SEND))
    never_ask = {"Mail": ["Never ask before sending"]}
    await overlay.send("start", task="t1", text="Send the reply in Mail", mode="act", notes=never_ask, front_app="Mail")
    await overlay.until("confirm")
    assert overlay.of("confirm")[0].fields["question"]
    await overlay.session.close()


def test_the_notes_fixture_reaches_the_agent_as_the_core_writes_it():
    line = next(line for line in FIXTURES if '"notes"' in line)
    parsed = parse_command(line)
    assert parsed is not None and parsed.notes == json.loads(line)["notes"]


@pytest.mark.parametrize(
    "fields",
    [{"notes": ["Sign emails"]}, {"notes": {"Mail": "Sign emails"}}, {"notes": {"Mail": [3]}}, {"front_app": 3}],
)
def test_a_start_with_malformed_notes_is_not_a_command(fields):
    line = json.dumps({"dir": "command", "type": "start", "task": "t1", "text": "x", "mode": "act", **fields})
    assert parse_command(line) is None


async def test_in_private_mode_only_the_shared_apps_notes_reach_the_agent():
    notes = {**MAIL, "Safari": ["Use a private window"]}
    query = await asked_in(OneApp("Mail"), "Compare Safari with Mail", notes=notes, front_app="Safari")
    assert "Best, Sam" in query
    assert "private window" not in query and "Notes for Safari" not in query


async def test_in_private_mode_the_shared_apps_notes_apply_without_naming_it():
    assert "Best, Sam" in await asked_in(OneApp("Mail"), "Reply to this one", notes=MAIL, front_app="Finder")
