"""What the model is told about a mode in which it must not act."""

from .protocol import MODES

_GUIDE = (
    "You are guiding the user, so you must not act. Look at the screen first. Then perform each step "
    "the user needs as a computer_use call with a short imperative title naming where to click, "
    'such as "Click Export, top right". Those calls will not run; they will be shown to the user one by one. '
    "In the code, not the title, name the spot to click as computer.point((x, y)) with the numbers written "
    "out, in pixels of your latest desktop screenshot, so it can be circled on screen. "
    "If you preview a spot, title that call as the step the user should take. "
    "After each one, continue to the next step. Finish with a one-line summary."
)
_DRY = (
    "This is a dry run. Look at the screen first. Calls that click or type will not run; "
    "they are recorded as the plan. Plan the whole task, one computer_use call per step with a short "
    "imperative title, and after each one continue to the next step. "
    "Finish with a one-line summary of what you would do."
)
# The gate reads step titles to decide when to ask the user, so ask for titles it can read.
_ACT = (
    "Give each computer_use call a short imperative title that says what it does. "
    "If a step sends, deletes, removes, empties, pays, buys, purchases, submits, posts, publishes "
    "or transfers something, or types a password or passcode, start its title with that word, "
    'such as "Send the reply to Mara" or "Delete the old drafts".'
)
# The agent's own instructions are in English; this keeps a non-English request answered in its language.
_LANGUAGE = (
    "Write every title and reply in the same language as the request below, "
    "even where your other instructions use another language. "
)
_PREAMBLES = {"act": _LANGUAGE + _ACT, "dry": _LANGUAGE + _DRY, "guide": _LANGUAGE + _GUIDE}
assert set(_PREAMBLES) == set(MODES)


def mode_preamble(mode: str) -> str:
    """The instruction that goes before a request in this mode."""
    if mode not in _PREAMBLES:
        raise ValueError(f"Unknown mode: {mode}")
    return _PREAMBLES[mode]


def with_preamble(mode: str, text: str) -> str:
    """The request as the model should receive it in this mode."""
    return f"{mode_preamble(mode)}\n\n{text}"
