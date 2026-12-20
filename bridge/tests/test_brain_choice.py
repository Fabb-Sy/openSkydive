"""The Qwen brain as the person's choice: the app sets OPENSKYDIVE_BRAIN from Settings, Private mode never runs it,
and each run tells the panel which model it asks."""

from openskydive_bridge import __main__ as bridge_main
from openskydive_bridge import live_qwen
from openskydive_bridge.fake_agent import DEMO_SCRIPT, FakeAgent
from openskydive_bridge.session import Session
from openskydive_bridge.scope import EveryApp

from .test_session import command

BRAIN = {"OPENSKYDIVE_BRAIN": "qwen-omni"}


def _args(*argv):
    return bridge_main._arguments(list(argv))


def _clean(monkeypatch):
    for name in ("OPENSKYDIVE_BRAIN", "OPENSKYDIVE_AGENT", "OPENSKYDIVE_PROVIDER", "OPENSKYDIVE_MODEL"):
        monkeypatch.delenv(name, raising=False)


def test_private_mode_drops_the_brain_from_the_agents_environment(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("OPENSKYDIVE_BRAIN", "qwen-omni")
    assert bridge_main._agent_env(_args())["OPENSKYDIVE_BRAIN"] == "qwen-omni"
    for private in (_args("--private-app", "Mail"), _args("--private-app", "")):
        env = bridge_main._agent_env(private)
        assert "OPENSKYDIVE_BRAIN" not in env
        assert bridge_main._task_model(private, env) == ("openrouter/anthropic/claude-haiku-5.5", False)


def test_the_label_names_the_brain_only_when_the_jiuwen_agent_runs_it(monkeypatch):
    _clean(monkeypatch)
    args = _args()
    assert bridge_main._task_model(args, {}) == ("openrouter/anthropic/claude-haiku-5.5", False)
    assert bridge_main._task_model(args, {"OPENSKYDIVE_PROVIDER": "ollama", "OPENSKYDIVE_MODEL": "qwen3-vl"}) == (
        "ollama/qwen3-vl", False)
    assert bridge_main._task_model(args, BRAIN) == (live_qwen.MODEL, True)
    # The classic agent has no brain seat: it runs the configured model, and the label says so.
    assert bridge_main._task_model(args, {**BRAIN, "OPENSKYDIVE_AGENT": "classic"})[1] is False
    # A misspelt choice runs no model (each task fails with why): no label.
    assert bridge_main._task_model(args, {"OPENSKYDIVE_BRAIN": "gemini"}) is None
    assert bridge_main._task_model(_args("--fake"), BRAIN) is None


async def test_each_run_says_its_model_right_after_thinking():
    events = []
    session = Session(FakeAgent(DEMO_SCRIPT, step_delay=0), events.append, scope=EveryApp(), confirm=False,
                      task_model=(live_qwen.MODEL, True))
    try:
        await session.handle(command("start", task="t1", text="Export this report", mode="dry"))
        kinds = [e.type for e in events]
        at = kinds.index("thinking")
        assert events[at + 1].type == "task_model"
        assert dict(events[at + 1].fields) == {"task": "t1", "model": live_qwen.MODEL, "brain": True}
    finally:
        await session.close()


async def test_no_label_without_a_model():
    events = []
    session = Session(FakeAgent(DEMO_SCRIPT, step_delay=0), events.append, scope=EveryApp(), confirm=False)
    try:
        await session.handle(command("start", task="t1", text="Export this report", mode="dry"))
        assert "task_model" not in [e.type for e in events]
    finally:
        await session.close()
