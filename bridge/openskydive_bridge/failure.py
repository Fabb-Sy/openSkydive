"""Why a run failed, in a sentence a person can act on.

openJiuwen wraps provider errors (bad key, no credits) in its own error whose text may be
just its class name, so the whole chain of causes is read.
"""

import re

PLAIN_FAILURE = "The agent stopped unexpectedly"
_ADDRESS = re.compile(r"https?://\S+?(?=[\s,;)]|$)")

# (pattern, reason). The first match in any message of the chain wins.
_KNOWN = (
    (
        re.compile(r"\b402\b|more credits|insufficient (credits|funds|balance)|payment required", re.I),
        "Your model account is out of credits.",
    ),
    (
        re.compile(r"\b401\b|no auth credentials|user not found|invalid.{0,20}api key|incorrect api key|unauthori[sz]ed", re.I),
        "The model key was refused. Paste a new one from the menu bar: Permissions and key…",
    ),
    (re.compile(r"\b429\b|rate.?limit", re.I), "The model is busy right now. Try again in a moment."),
    # The conversation outgrew the model's window (docs/jiuwen-agent.md): providers say it in their own words, often
    # inside a plain "400 Bad Request" whose text is only the URL. The phrases are openJiuwen's own overflow test's.
    (
        re.compile(r"context.?length|maximum context|context.?window|context limit|prompt (is )?too long|"
                   r"input (is )?too long|too many tokens|range of input length", re.I),
        "The task's conversation grew longer than the model can read at once. Start a new task for the rest, or "
        "choose a model with a larger context window in Settings → Models.",
    ),
    (
        re.compile(r"\b404\b.{0,40}(model|endpoint)|no endpoints found|model.{0,20}not (found|exist)", re.I),
        "That model isn't available. Pick another in Settings → Models.",
    ),
    # A model that checks thinking blocks, without that setting: its name was not recognised.
    (
        re.compile(r"signature.{0,40}thinking.{0,80}bound to a different conversation", re.I | re.S),
        "The model refused its earlier reasoning because openSkydive trims old screenshots. Choose the model "
        "by its full name, such as claude-sonnet-5-5, in Settings → Models.",
    ),
    # The setting that lets Anthropic drop outdated thinking (model_config.DROP_OUTDATED_THINKING) was refused:
    # its beta was withdrawn or renamed.
    (
        re.compile(r"thinking-binding-controls|block_binding|prefix_mismatch_behavior.{0,40}(not permitted|invalid|unknown)", re.I),
        "Anthropic refused openSkydive's thinking setting (beta thinking-binding-controls-2026-08-01), so "
        "openSkydive needs an update. Until then, choose another provider in Settings → Models.",
    ),
)


def _messages(error: BaseException) -> list[str]:
    """The text of the error and of everything that caused it, outermost first."""
    seen, texts = set(), []
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        texts.append(str(current))
        current = current.__cause__ or current.__context__
    return texts


def _first_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0] if lines else ""


def reason_for(error: BaseException) -> str:
    messages = _messages(error)
    for pattern, reason in _KNOWN:
        for text in messages:
            if pattern.search(text):
                if "out of credits" in reason:
                    address = _ADDRESS.search(text)
                    if address:
                        return f"{reason} Add some at {address.group(0)}"
                return reason
    # The innermost message is usually the most specific; skip ones that only name a class.
    for text in reversed(messages):
        line = _first_line(text)
        if line and not re.fullmatch(r"\w*(Error|Exception)", line):
            return line
    return PLAIN_FAILURE
