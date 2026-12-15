"""OpenAI-compatible model (OpenRouter and others) against a local fake HTTP server: no network, no key."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest

from openskydive.planner import Planner, make_observation
from openskydive.planner.model import (
    endpoint_label, have_credentials, make_model, model_id, needed_variable, provider,
)
from openskydive.planner.openai_model import ModelError, OpenAICompatModel
from openskydive.planner.plan import PlanPlanner

HERE = Path(__file__).parent
SAFARI = (HERE / "tree_safari_dry_page.txt").read_text()
KEY_VAR = "OSD_FAKE_ENDPOINT_KEY"  # a test-only variable; holds a placeholder, never a real key
NULLS = {"element": None, "target": None, "to_target": None, "text": None, "dx": None, "dy": None,
         "seconds": None, "risky": False, "reason": "x"}


class FakeFrame:
    def __init__(self, h=300, w=500):
        self.pixels = np.full((h, w, 4), 90, dtype=np.uint8)

    def to_point(self, px, py):
        return (px / 2, py / 2)


OBS = make_observation(SAFARI, FakeFrame(), screenshot="always")


class FakeEndpoint:
    """Answers POST /chat/completions with scripted (status, body, headers) and records requests."""

    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                status, payload, headers = outer.replies.pop(0)
                data = json.dumps(payload).encode()
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/api/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def endpoint(monkeypatch):
    monkeypatch.setenv(KEY_VAR, "placeholder-not-a-key")
    made = []

    def make(*replies):
        ep = FakeEndpoint(replies)
        made.append(ep)
        return ep, OpenAICompatModel("anthropic/claude-sonnet-5.5", ep.base, KEY_VAR, cache=True, backoff=0)
    yield make
    for ep in made:
        ep.close()


def tool_reply(name, args, finish="tool_calls", call_id="call_1", usage=None):
    raw = args if isinstance(args, str) else json.dumps(args)
    return (200, {"choices": [{"finish_reason": finish, "message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": raw}}]}}],
        "usage": usage or {"prompt_tokens": 3000, "completion_tokens": 120,
                           "prompt_tokens_details": {"cached_tokens": 1500, "cache_write_tokens": 0}}}, None)


def text_reply(text, finish="stop"):
    return (200, {"choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": text}}],
                  "usage": {"prompt_tokens": 10, "completion_tokens": 5}}, None)


# ---- request shape and parsing ---------------------------------------------------------------


def test_planner_request_shape_and_action(endpoint):
    ep, model = endpoint(tool_reply("act", {**NULLS, "kind": "click", "element": "16"}))
    d = Planner(model)("Choose Banana.", OBS, [])
    assert d.action.kind == "click" and d.action.element == OBS.element_id("16") and d.calls == 1
    assert d.usage == {"input_tokens": 1500, "output_tokens": 120, "cache_read_input_tokens": 1500,
                       "cache_creation_input_tokens": 0}
    req = ep.requests[0]
    assert req["path"] == "/api/v1/chat/completions"
    assert req["headers"]["Authorization"] == "Bearer placeholder-not-a-key"
    b = req["body"]
    assert b["model"] == "anthropic/claude-sonnet-5.5" and b["max_tokens"] == 2048
    assert b["tool_choice"] == "auto" and b["parallel_tool_calls"] is False and b["reasoning_effort"] == "low"
    fn = b["tools"][0]["function"]
    assert b["tools"][0]["type"] == "function" and fn["name"] == "act" and fn["strict"] is True
    assert fn["parameters"]["required"] == ["kind", "label", "element", "target", "to_target", "text", "dx", "dy",
                                            "seconds", "risky", "reason"]
    system, user = b["messages"]
    assert system["role"] == "system" and system["content"][0]["cache_control"] == {"type": "ephemeral"}
    image, text = user["content"]
    assert image["type"] == "image_url" and image["image_url"]["url"].startswith("data:image/png;base64,iVBOR")
    assert text["type"] == "text" and "Task: Choose Banana." in text["text"]


def test_retry_after_invalid_tool_call_sends_tool_message(endpoint):
    ep, model = endpoint(tool_reply("act", {**NULLS, "kind": "click", "element": "999"}, call_id="c9"),
                         tool_reply("act", {**NULLS, "kind": "click", "element": "16"}, call_id="c10"))
    d = Planner(model)("Choose Banana.", OBS, [])
    assert d.action.element == OBS.element_id("16") and d.calls == 2 and len(d.errors) == 1
    msgs = ep.requests[1]["body"]["messages"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "tool"]
    call = msgs[2]["tool_calls"][0]
    assert call["id"] == "c9" and call["function"]["name"] == "act"
    assert json.loads(call["function"]["arguments"])["element"] == "999"
    assert msgs[3]["tool_call_id"] == "c9" and msgs[3]["content"].startswith("Error: Invalid:")


def test_text_only_reply_gets_a_nudge_then_gives_up_as_ask(endpoint):
    ep, model = endpoint(text_reply("I think I should click Banana."), text_reply("Still thinking."))
    d = Planner(model)("Choose Banana.", OBS, [])
    assert d.action.kind == "ask" and d.calls == 2
    msgs = ep.requests[1]["body"]["messages"]
    assert msgs[2] == {"role": "assistant", "content": "I think I should click Banana."}
    assert msgs[3]["role"] == "user" and "Call the act tool now" in msgs[3]["content"]


def test_bad_json_arguments_are_invalid_and_sent_back_verbatim(endpoint):
    ep, model = endpoint(tool_reply("act", '{"kind": "click", "elem'),
                         tool_reply("act", {**NULLS, "kind": "done", "text": "ok"}))
    d = Planner(model)("t", OBS, [])
    assert d.action.kind == "done" and d.calls == 2
    assert ep.requests[1]["body"]["messages"][2]["tool_calls"][0]["function"]["arguments"] == '{"kind": "click", "elem'


def test_refusal_becomes_ask(endpoint):
    _, model = endpoint(text_reply("", finish="content_filter"))
    d = Planner(model)("t", OBS, [])
    assert d.action.kind == "ask" and d.errors == ["refusal"]


def test_plan_planner_and_done_check_run_on_top(endpoint):
    step = {**NULLS, "kind": "click", "element": "16", "expect": {"kind": "region_change", "text": None},
            "stream": "none", "also": [], "until": None, "count": None}
    done = {**NULLS, "kind": "done", "text": "Banana is chosen.", "expect": {"kind": "none", "text": None},
            "stream": "none", "also": [], "until": None, "count": None}
    ep, model = endpoint(tool_reply("plan", {"steps": [step]}), tool_reply("plan", {"steps": [done]}))
    d = PlanPlanner(model)("Choose Banana.", OBS, [])
    assert [s.action.kind for s in d.steps] == ["click"]
    d = PlanPlanner(model)("Choose Banana.", OBS, [], "the plan finished: is the task done?")
    assert d.steps[0].action.kind == "done"
    assert ep.requests[0]["body"]["tools"][0]["function"]["name"] == "plan"
    assert "Why you are asked now: the plan finished" in ep.requests[1]["body"]["messages"][1]["content"][-1]["text"]


# ---- errors ----------------------------------------------------------------------------------


def test_rate_limit_is_retried_then_succeeds(endpoint):
    ep, model = endpoint((429, {"error": {"message": "slow down"}}, {"Retry-After": "0"}),
                         tool_reply("act", {**NULLS, "kind": "done", "text": "ok"}))
    assert Planner(model)("t", OBS, []).action.kind == "done" and len(ep.requests) == 2


def test_client_error_is_not_retried_and_hides_the_key(endpoint):
    ep, model = endpoint((401, {"error": {"message": "No auth credentials found", "code": 401}}, None))
    with pytest.raises(ModelError, match="HTTP 401: No auth credentials found") as e:
        Planner(model)("t", OBS, [])
    assert e.value.status == 401 and len(ep.requests) == 1 and "placeholder" not in str(e.value)


def test_error_in_a_200_body_and_persistent_overload(endpoint):
    _, model = endpoint((200, {"error": {"message": "Provider returned error", "code": 502}}, None),
                        (200, {"error": {"message": "Provider returned error", "code": 502}}, None),
                        (503, {"error": {"message": "overloaded"}}, None))
    with pytest.raises(ModelError, match="overloaded"):
        Planner(model)("t", OBS, [])


def test_missing_key_variable_fails_before_any_request(endpoint, monkeypatch):
    ep, model = endpoint()
    monkeypatch.delenv(KEY_VAR)
    with pytest.raises(ModelError, match=f"{KEY_VAR} is not set"):
        Planner(model)("t", OBS, [])
    assert ep.requests == []


# ---- selection -------------------------------------------------------------------------------


def test_selection_from_environment():
    assert provider({}) == "anthropic" and not have_credentials({})
    assert needed_variable({}) == "ANTHROPIC_API_KEY (or OPENROUTER_API_KEY)"
    assert provider({"ANTHROPIC_API_KEY": "x"}) == "anthropic" and have_credentials({"ANTHROPIC_API_KEY": "x"})
    both = {"ANTHROPIC_API_KEY": "x", "OPENROUTER_API_KEY": "y"}
    assert provider(both) == "anthropic"  # Anthropic direct stays the default
    only_or = {"OPENROUTER_API_KEY": "y"}
    assert provider(only_or) == "openrouter" and have_credentials(only_or)
    assert model_id(None, only_or) == "anthropic/claude-sonnet-5.5"
    assert model_id("claude-sonnet-5-5", only_or) == "anthropic/claude-sonnet-5.5"
    assert model_id("claude-haiku-5-5", only_or) == "anthropic/claude-haiku-5.5"
    assert model_id("claude-sonnet-5-5", {"ANTHROPIC_API_KEY": "x"}) == "claude-sonnet-5-5"
    forced = {**both, "OPENSKYDIVE_PROVIDER": "openrouter", "OPENSKYDIVE_MODEL": "anthropic/claude-haiku-5.5"}
    assert provider(forced) == "openrouter" and model_id("claude-sonnet-5-5", forced) == "anthropic/claude-haiku-5.5"
    assert not have_credentials({"OPENSKYDIVE_PROVIDER": "openrouter", "ANTHROPIC_API_KEY": "x"})
    assert needed_variable({"OPENSKYDIVE_PROVIDER": "openrouter"}) == "OPENROUTER_API_KEY"
    assert have_credentials({"OPENSKYDIVE_PROVIDER": "ollama"})
    assert not have_credentials({"OPENSKYDIVE_PROVIDER": "nope"})
    custom = {"OPENSKYDIVE_API_BASE": "http://127.0.0.1:9/v1"}
    assert provider(custom) == "custom" and have_credentials(custom)
    assert endpoint_label(None, only_or) == "OpenRouter (anthropic/claude-sonnet-5.5)"
    assert endpoint_label("claude-sonnet-5-5", {}) == "Anthropic (claude-sonnet-5-5)"


def test_make_model_builds_the_openai_compatible_model():
    m = make_model("claude-sonnet-5-5", env={"OPENROUTER_API_KEY": "y"})
    assert isinstance(m, OpenAICompatModel)
    assert (m.api_base, m.api_key_env, m.model, m.cache) == (
        "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "anthropic/claude-sonnet-5.5", True)
    from openskydive.planner import ACT_TOOL
    assert not m.strict and "strict" not in m.request_body([], [ACT_TOOL], [])["tools"][0]["function"]
    m = make_model(env={"OPENSKYDIVE_API_BASE": "http://127.0.0.1:9/v1/", "OPENSKYDIVE_API_KEY": "z",
                        "OPENSKYDIVE_MODEL": "local-vlm"}, effort=None)
    assert (m.api_base, m.api_key_env, m.model, m.cache, m.effort) == (
        "http://127.0.0.1:9/v1", "OPENSKYDIVE_API_KEY", "local-vlm", False, None)
    assert m.strict
    with pytest.raises(ValueError, match="Unknown OPENSKYDIVE_PROVIDER"):
        make_model(env={"OPENSKYDIVE_PROVIDER": "nope"})
