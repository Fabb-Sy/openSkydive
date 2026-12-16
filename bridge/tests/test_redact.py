import io
import json
import logging
import sys
import time

import pytest

from openskydive_bridge.failure import reason_for
from openskydive_bridge.mapping import EventMapper
from openskydive_bridge.protocol import Event, StepAnswer, encode_event, encode_reply
from openskydive_bridge.redact import REDACTED, Redactor, scrub_stderr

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
    return json.loads(encode_event(event, redactor.scrub))


@pytest.fixture
def scrubbed_stderr(monkeypatch):
    """Starts scrubbing a fresh stderr; called in the test, since output capture swaps stderr before it."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    text = io.StringIO()

    def start(redactor: Redactor) -> io.StringIO:
        monkeypatch.setattr(sys, "stderr", text)
        scrub_stderr(redactor)
        return text

    yield start
    root.handlers[:] = handlers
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


def test_logged_messages_and_tracebacks_leave_out_the_key(scrubbed_stderr):
    stderr = scrubbed_stderr(Redactor.from_env(ENV))
    logging.getLogger("httpx").info("HTTP Request: POST %s", f"https://example.test/v1?token={KEY}")
    logging.getLogger("openjiuwen").error("Model call failed", exc_info=chained(f"rejected {KEY}"))
    text = stderr.getvalue()
    assert KEY not in text
    assert text.count(REDACTED) >= 2
    assert "Model call failed" in text


def test_an_uncaught_error_is_written_without_the_key(scrubbed_stderr):
    stderr = scrubbed_stderr(Redactor.from_env(ENV))
    error = chained(f"rejected {KEY}")
    sys.__excepthook__(type(error), error, error.__traceback__)
    assert "rejected" in stderr.getvalue() and KEY not in stderr.getvalue()


def test_text_printed_past_the_logger_is_written_without_the_key(scrubbed_stderr):
    stderr = scrubbed_stderr(Redactor.from_env(ENV))
    print("retrying with", KEY, file=sys.stderr)
    assert stderr.getvalue() == f"retrying with {REDACTED}\n"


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
        ("Authorization: Bearer abc.DEF-123_xyz.456", "abc.DEF-123_xyz.456", "Authorization: Bearer"),
        ("Incorrect API key provided: sk-proj-AbC123dEf456gHi789", "AbC123dEf456gHi789", "Incorrect API key"),
        ("GET https://example.test/v1beta/models?key=AIzaSyA1b2C3d4E5f6 400", "AIzaSyA1b2C3d4E5f6", "/models?key="),
        ("bad config api_key=zzz9999yyy0000xxx, retrying", "zzz9999yyy0000xxx", ", retrying"),
        ("refresh failed: access_token=ya29.a0AfB_byC1d2E3f4", "ya29.a0AfB_byC1d2E3f4", "access_token="),
        ("client({'api_key': 'k-ant-778899aabbccdd'})", "k-ant-778899aabbccdd", "client({'api_key': '"),
        ('headers {"x-api-key": "k-ant-778899aabbccdd"}', "k-ant-778899aabbccdd", '{"x-api-key": "'),
        ("x-goog-api-key: AIzaSyA1b2C3d4E5f6 was rejected", "AIzaSyA1b2C3d4E5f6", "was rejected"),
        ("GET /v1/models?apikey=AIzaSyA1b2C3d4E5f6g7h8 403", "AIzaSyA1b2C3d4E5f6g7h8", "?apikey="),
        ("ApiKey: AIzaSyA1b2C3d4E5f6g7h8 is not valid", "AIzaSyA1b2C3d4E5f6g7h8", "is not valid"),
        ("proxy http://kai:hunter22@proxy.local:8080 refused", "hunter22", "@proxy.local:8080 refused"),
    ],
)
def test_keys_the_app_does_not_know_are_scrubbed_by_their_shape(text, secret, kept):
    scrubbed = Redactor.from_env({}).scrub(text)
    assert secret not in scrubbed
    assert REDACTED in scrubbed and kept in scrubbed


@pytest.mark.parametrize(
    "text",
    [
        "Click the bearer bonds folder",
        "Open risk-sk-assessment-document-final",
        "press(key=k)",
        "Type api-key: in the search box",
        "Set max_tokens=8192 and monkey=banana_bread_recipe_2026",
        "Saved Q3-revenue.pdf to Desktop",
        "Press shortcut key: Command+Shift+Option+Escape",
        "Search for sk-learn-documentation-tutorials",
        'set "theme_key": "solarized-dark-high-contrast"',
    ],
)
def test_ordinary_titles_and_summaries_are_left_alone(text):
    assert Redactor.from_env({}).scrub(text) == text


@pytest.mark.parametrize("unit", ["a-", "key=", "Bearer ", "sk-", "://u:"])
def test_long_key_like_text_is_scrubbed_in_linear_time(unit):
    text = unit * (200_000 // len(unit))
    started = time.perf_counter()
    Redactor.from_env(ENV).scrub(text)
    assert time.perf_counter() - started < 1.0


def test_a_step_reply_to_the_calling_agent_is_sent_without_the_key():
    text = {"type": "text", "text": f"Traceback: Authorization failed for {KEY}"}
    answer = StepAnswer("s1", "ran", (text,), is_error=True, note=f"retry with {KEY}")
    line = encode_reply(answer, Redactor.from_env(ENV).scrub)
    assert KEY not in line
    assert json.loads(line)["content"][0]["text"] == f"Traceback: Authorization failed for {REDACTED}"


def test_a_step_reply_keeps_the_screenshot_pixels_as_they_were():
    # Pixels are not text: one that happened to contain a key's letters would be corrupted by scrubbing.
    image = {"type": "image", "data": f"iVBOR{KEY}w0KGgo=", "mimeType": "image/png"}
    line = encode_reply(StepAnswer("s1", "ran", (image,)), Redactor.from_env(ENV).scrub)
    assert json.loads(line)["content"] == [image]


def test_a_data_field_outside_an_image_block_is_scrubbed():
    block = {"type": "resource", "data": f"token {KEY}"}
    line = encode_reply(StepAnswer("s1", "ran", (block,)), Redactor.from_env(ENV).scrub)
    assert KEY not in line


def test_a_questions_picture_is_kept_as_it_was_and_its_words_are_scrubbed():
    preview = f"data:image/jpeg;base64,/9j/{KEY}AAA="
    event = Event("confirm", {"task": "t1", "id": "c1", "question": f"Use {KEY}?", "allow": "Allow",
                              "preview": preview, "screen_text": [f"token {KEY}"]})
    sent = json.loads(encode_event(event, Redactor.from_env(ENV).scrub))
    assert sent["preview"] == preview
    assert KEY not in sent["question"] and KEY not in sent["screen_text"][0]
    other = json.loads(encode_event(Event("step", {"task": "t1", "preview": f"x {KEY}"}), Redactor.from_env(ENV).scrub))
    assert KEY not in other["preview"]  # only a confirm's picture is pixels
