import io
import json
import logging
import sys
import warnings

import pytest

from openskydive_bridge.failure import reason_for
from openskydive_bridge.mapping import EventMapper
from openskydive_bridge.protocol import Event, encode_event
from openskydive_bridge.redact import REDACTED, Redactor, log_to

# Matches no generic pattern: only knowing it as the value of a key variable can catch it.
KEY = "or-v1-3f9c2a7be41d90"
ENV = {"OPENROUTER_API_KEY": KEY}


class FrameworkError(Exception):
    """Stands for openJiuwen's wrapper, whose own text says nothing useful."""


def chained(message: str) -> Exception:
    try:
        try:
            raise RuntimeError(message)
        except RuntimeError as inner:
            raise FrameworkError("FrameworkError") from inner
    except FrameworkError as outer:
        return outer


def sent(event: Event, redactor: Redactor) -> dict:
    return json.loads(encode_event(event, redactor))


@pytest.fixture
def stream():
    root = logging.getLogger()
    handlers, level, hook = root.handlers[:], root.level, sys.excepthook
    text = io.StringIO()
    yield text
    logging.captureWarnings(False)
    root.handlers[:], sys.excepthook = handlers, hook
    root.setLevel(level)


def test_a_failure_whose_inner_message_echoes_the_key_is_sent_without_it():
    error = chained(f"Connection to https://openrouter.ai/api/v1 failed for token {KEY}")
    line = sent(Event("failed", {"task": "t1", "reason": reason_for(error), "detail": ""}), Redactor.from_env(ENV))
    assert KEY not in line["reason"]
    assert REDACTED in line["reason"]
    assert line["task"] == "t1"


def test_a_tool_error_that_echoes_the_key_is_sent_without_it():
    redactor = Redactor.from_env(ENV)
    events = EventMapper("t1").map("tool_error", {"name": "run", "error": f"NameError: {KEY}"})
    lines = [sent(event, redactor) for event in events]
    assert lines and all(KEY not in json.dumps(line) for line in lines)


def test_logged_messages_and_tracebacks_leave_out_the_key(stream):
    log_to(stream, Redactor.from_env(ENV))
    logging.getLogger("httpx").info("HTTP Request: POST %s", f"https://example.test/v1?token={KEY}")
    logging.getLogger("openjiuwen").error("Model call failed", exc_info=chained(f"rejected {KEY}"))
    text = stream.getvalue()
    assert KEY not in text
    assert text.count(REDACTED) >= 2
    assert "Model call failed" in text


def test_an_uncaught_error_is_logged_without_the_key(stream):
    log_to(stream, Redactor.from_env(ENV))
    error = chained(f"rejected {KEY}")
    sys.excepthook(type(error), error, error.__traceback__)
    assert "rejected" in stream.getvalue() and KEY not in stream.getvalue()


def test_warnings_are_logged_without_the_key(stream):
    log_to(stream, Redactor.from_env(ENV))
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.warn(f"retrying with {KEY}")
    assert "retrying with" in stream.getvalue() and KEY not in stream.getvalue()


@pytest.mark.parametrize(
    "variable", ["OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENSKYDIVE_API_KEY"]
)
def test_the_key_of_every_provider_is_scrubbed(variable):
    assert Redactor.from_env({variable: KEY}).scrub(f"refused {KEY}.") == f"refused {REDACTED}."


def test_the_key_is_scrubbed_even_when_its_variable_has_spaces_around_it():
    assert Redactor.from_env({"OPENAI_API_KEY": f"  {KEY}\n"}).scrub(KEY) == REDACTED


def test_a_longer_key_that_starts_with_a_shorter_one_is_scrubbed_whole():
    redactor = Redactor.from_env({"OPENAI_API_KEY": KEY, "OPENSKYDIVE_API_KEY": f"{KEY}tail99"})
    assert redactor.scrub(f"bad key {KEY}tail99") == f"bad key {REDACTED}"


def test_a_key_of_exactly_the_minimum_length_is_scrubbed():
    assert Redactor.from_env({"OPENAI_API_KEY": "k3y-8chr"}).scrub("refused k3y-8chr") == f"refused {REDACTED}"


def test_blank_and_very_short_values_leave_text_alone():
    redactor = Redactor.from_env({"OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "  ", "GEMINI_API_KEY": "x"})
    assert redactor.scrub("Couldn't find Export in Ledger") == "Couldn't find Export in Ledger"


@pytest.mark.parametrize(
    ("text", "secret", "kept"),
    [
        ("Authorization: Bearer abc.DEF-123_xyz", "abc.DEF-123_xyz", "Authorization: Bearer"),
        ("Incorrect API key provided: sk-proj-AbC123dEf456gHi789", "AbC123dEf456gHi789", "Incorrect API key"),
        ("GET https://generativelanguage.googleapis.com/v1beta/models?key=AIzaSyA1b2C3 400", "AIzaSyA1b2C3", "/models?key="),
        ("bad config api_key=zzz9999yyy, retrying", "zzz9999yyy", ", retrying"),
        ("x-api-key: k-ant-778899 was rejected", "k-ant-778899", "was rejected"),
        ("proxy http://kai:hunter22@proxy.local:8080 refused", "hunter22", "@proxy.local:8080 refused"),
    ],
)
def test_keys_the_app_does_not_know_are_scrubbed_by_their_shape(text, secret, kept):
    scrubbed = Redactor.from_env({}).scrub(text)
    assert secret not in scrubbed
    assert REDACTED in scrubbed and kept in scrubbed
