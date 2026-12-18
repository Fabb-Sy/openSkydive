import pytest

from openskydive_bridge.failure import reason_for

CREDITS = (
    "Error code: 402 - This request requires more credits, or fewer max_tokens. You requested up to 65536 "
    "tokens, but can only afford 926. To increase, visit https://openrouter.ai/settings/credits and add more credits"
)


class FrameworkError(Exception):
    """Stands for openJiuwen's wrapper, whose own text may say nothing useful."""


def wrapped(message: str) -> Exception:
    try:
        try:
            raise RuntimeError(message)
        except RuntimeError as inner:
            raise FrameworkError("FrameworkError") from inner
    except FrameworkError as outer:
        return outer


def test_out_of_credits_says_so_and_where_to_add_them():
    reason = reason_for(wrapped(CREDITS))
    assert "out of credits" in reason
    assert "https://openrouter.ai/settings/credits" in reason


def test_out_of_credits_without_an_address_still_says_so():
    assert "out of credits" in reason_for(RuntimeError("Error code: 402 - Payment Required"))


@pytest.mark.parametrize(
    "message",
    ["Error code: 401 - No auth credentials found", "Error code: 401 - User not found.", "Incorrect API key provided"],
)
def test_a_refused_key_says_where_to_paste_a_new_one(message):
    reason = reason_for(wrapped(message))
    assert "key was refused" in reason
    assert "Permissions and key" in reason


def test_rate_limits_ask_to_try_again():
    assert "try again" in reason_for(RuntimeError("Error code: 429 - Rate limit exceeded")).lower()


def test_an_unknown_model_points_to_settings():
    reason = reason_for(RuntimeError("Error code: 404 - No endpoints found for anthropic/claude-haiku-9"))
    assert "Settings" in reason and "Models" in reason


def test_anything_else_keeps_the_first_line_of_the_innermost_message():
    assert reason_for(wrapped("Couldn't find Export in Ledger\nTraceback ...")) == "Couldn't find Export in Ledger"


def test_an_empty_error_has_a_plain_reason():
    assert reason_for(RuntimeError("")) == "The agent stopped unexpectedly"


@pytest.mark.parametrize("message", [
    "Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', 'message': "
    "'thinking.block_binding: Extra inputs are not permitted'}}",
    "Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', 'message': "
    "'Unexpected value(s) `thinking-binding-controls-2026-08-01` for the `anthropic-beta` header.'}}",
])
def test_a_withdrawn_thinking_beta_names_the_setting_instead_of_a_raw_400(message):
    reason = reason_for(wrapped(message))
    assert "thinking-binding-controls-2026-08-01" in reason and "update" in reason


def test_thinking_refused_for_an_unrecognised_model_name_says_to_use_the_full_name():
    message = ("400 messages.13.content.0: Invalid `signature` in `thinking` block. The block is bound to a different "
               "conversation. Remove the block, or set `thinking.block_binding.prefix_mismatch_behavior` to "
               "\"drop_block\".")
    reason = reason_for(wrapped(message))
    assert "full name" in reason and "claude-sonnet-5-5" in reason



@pytest.mark.parametrize("message", [
    "Error code: 400 - {'error': {'message': \"This model's maximum context length is 128000 tokens. However, your "
    "messages resulted in 131072 tokens.\", 'code': 'context_length_exceeded'}}",
    "prompt is too long: 210000 tokens > 200000 maximum",
    "Input is too long for requested model.",
])
def test_a_conversation_longer_than_the_model_window_says_so_and_what_to_do(message):
    """(review of #160, F3) The person used to see "Client error '400 Bad Request' for url ..." and nothing else."""
    reason = reason_for(wrapped(message))
    assert reason.startswith("The task's conversation grew longer than the model can read at once.")
    assert "Settings → Models" in reason


def test_a_plain_bad_request_is_not_taken_for_a_full_context():
    assert reason_for(wrapped("Client error '400 Bad Request' for url 'https://openrouter.ai/api/v1/chat'")) == (
        "Client error '400 Bad Request' for url 'https://openrouter.ai/api/v1/chat'")
