"""What the model is told about a mode in which it must not act."""

from .protocol import MODES
from .restart import PROMPT as RESTART_PROMPT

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
    "or transfers something, or types a password or passcode, start its title with that English word, "
    "even when the rest of the title is in another language, "
    'such as "Send the reply to Mara" or "Delete the old drafts". '
    # The gate asks before any step that takes over the mouse and keyboard (gate.takes_over_input).
    "Use App and Element calls, such as app.element(...).click() or app.type_text(...), wherever they work: "
    "they act on one app in the background. Input through computer itself, such as computer.click or "
    "computer.type_text, takes over the user's mouse and keyboard, so the user is asked first. "
    # Keys through computer go to the app in front (Authorizer): they run only where a global click aimed them.
    "computer.type_text, press_key and paste type into the app in front, so they run only after a "
    "computer.click or computer.drag has put it there."
)
# The agent's own instructions are in English; this keeps a non-English request answered in its language.
# It comes last, right before the request: placed first, with the restart paragraph after it, an English
# request got French or Spanish titles in about a third of model calls (offline, 12-16: 6 of 20; 0 of 20
# with it last, and a Chinese request still titled in Chinese 10 of 10).
_LANGUAGE = (
    " Write every title and reply in the same language as the request below, "
    "even where your other instructions use another language."
)
# Both agents keep one driver connection, which loses an app that quit or restarted (restart.py).
_RESTART = " " + RESTART_PROMPT
_PREAMBLES = {"act": _ACT + _RESTART + _LANGUAGE, "dry": _DRY + _RESTART + _LANGUAGE,
              "guide": _GUIDE + _RESTART + _LANGUAGE}
assert set(_PREAMBLES) == set(MODES)


def mode_preamble(mode: str) -> str:
    """The instruction that goes before a request in this mode."""
    if mode not in _PREAMBLES:
        raise ValueError(f"Unknown mode: {mode}")
    return _PREAMBLES[mode]


def with_preamble(mode: str, text: str) -> str:
    """The request as the model should receive it in this mode."""
    return f"{mode_preamble(mode)}\n\n{text}"
