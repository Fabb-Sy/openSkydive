"""The wire format: one JSON object per line, events out and commands in."""

import json
from dataclasses import asdict, dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Literal, Mapping

from .app_notes import is_app_notes
from .redact import scrub_tree

MODES = ("act", "dry", "guide")
Outcome = Literal["ran", "not_run", "stopped", "failed", "no_task"]

_STRING = (str,)
_BOOLEAN = (bool,)
_REQUIRED: Mapping[str, Mapping[str, tuple]] = {
    "start": {"task": _STRING, "text": _STRING, "mode": _STRING},
    "follow_up": {"task": _STRING, "text": _STRING},
    "stop": {"task": _STRING},
    "pause": {"task": _STRING},
    "resume": {"task": _STRING},
    "answer": {"task": _STRING, "id": _STRING, "allow": _BOOLEAN},
    "set_mode": {"mode": _STRING},
    "keys_ready": {"task": _STRING},
    "hands_ready": {"task": _STRING, "agreement": _STRING, "ok": _BOOLEAN},
    "drive": {"task": _STRING, "text": _STRING, "mode": _STRING},
    "step": {"task": _STRING, "id": _STRING, "title": _STRING, "code": _STRING},
    "finish": {"task": _STRING, "summary": _STRING},
    # Only the overlay sends it, on the user's click: no remote action and no tool makes this line.
    "set_live_voice": {"on": _BOOLEAN},
    "voice_pcm": {"pcm": _STRING},
    "voice_device_failed": {},
    "private_mode": {"on": _BOOLEAN},
}
# Fields the core may add to a request; a line that has one must have it in this shape.
_OPTIONAL: Mapping[str, Callable[[object], bool]] = {
    "voice_provider": lambda value: value in ("gemini", "qwen"),
    # set_live_voice, from the overlay's own switch only: a picture of the task's window with a sentence spoken while a
    # task runs (voice_screen), and of the screen with a sentence spoken while none runs (voice_screen_idle). Off when absent.
    "voice_screen": lambda value: isinstance(value, bool),
    "voice_screen_idle": lambda value: isinstance(value, bool),
    "notes": is_app_notes,
    "front_app": lambda value: isinstance(value, str),
    "ui": lambda value: isinstance(value, list) and all(isinstance(item, str) for item in value),
    # A follow_up typed while the task ran: a new instruction for that run, never a new run.
    "steer": lambda value: isinstance(value, bool),
}


@dataclass(frozen=True)
class Event:
    """Something the bridge tells the app."""

    type: str
    fields: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Command:
    """Something the app tells the bridge; its fields read as attributes."""

    type: str
    fields: Mapping[str, Any] = field(default_factory=dict)

    def __getattr__(self, name: str) -> Any:
        try:
            return self.fields[name]
        except KeyError:
            raise AttributeError(name) from None


@dataclass(frozen=True)
class StepAnswer:
    """What became of one step of a driven task, for the agent that sent it."""

    id: str
    outcome: Outcome
    content: tuple[Mapping[str, Any], ...] = ()
    is_error: bool = False
    note: str = ""


def encode_event(event: Event, scrub: Callable[[str], str]) -> str:
    return _line({"dir": "event", "type": event.type, **event.fields}, scrub)


def encode_reply(answer: StepAnswer, scrub: Callable[[str], str]) -> str:
    """A line for the one agent that sent a step; the app routes it by id and never shows it."""
    return _line({"dir": "reply", "type": "step_result", **asdict(answer)}, scrub)


def _line(message: Mapping[str, Any], scrub: Callable[[str], str]) -> str:
    return json.dumps(scrub_tree(message, scrub), ensure_ascii=False, separators=(",", ":"))


def _well_formed(data: Mapping[str, Any], required: Mapping[str, tuple]) -> bool:
    """Whether a command's fields have the types its kind needs, and any optional field its shape."""
    if any(not isinstance(data.get(name), types) for name, types in required.items()):
        return False
    if "mode" in required and data["mode"] not in MODES:
        return False
    return not any(name in data and not valid(data[name]) for name, valid in _OPTIONAL.items())


def parse_command(line: str) -> Command | None:
    """Return the command on this line, or None when it is not a valid one."""
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("dir") != "command":
        return None
    kind = data.get("type")
    required = _REQUIRED.get(kind) if isinstance(kind, str) else None
    if required is None or not _well_formed(data, required):
        return None
    fields = {name: value for name, value in data.items() if name not in ("dir", "type")}
    return Command(kind, MappingProxyType(fields))
