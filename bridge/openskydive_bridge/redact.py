"""Keeps model keys, tokens and proxy passwords out of the text the bridge sends and logs."""

import logging
import re
import sys
from dataclasses import dataclass
from types import TracebackType
from typing import Mapping, TextIO

from .model_config import KEY_VARIABLES

REDACTED = "[redacted]"
LOG_FORMAT = "%(levelname)s %(name)s: %(message)s"
# ponytail: shorter values are left to the shapes below so a one-letter key cannot blank every
# such letter; lower it if a provider issues keys this short.
MIN_SECRET_LENGTH = 8

# Group 1 is kept; the rest of the match is the secret.
_SHAPES = (
    re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"()\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?i)(\b(?:api[_-]?)?(?:key|token)=)[^\s&\"',;]+"),
    re.compile(r"(?i)(\b(?:x-(?:goog-)?)?api-key:\s*)[^\s\"',;]+"),
    re.compile(r"(://[^/\s:@]+:)[^/\s@]+(?=@)"),
)


@dataclass(frozen=True)
class Redactor:
    """Secrets to replace, longest first so a key that starts with another goes whole."""

    secrets: tuple[str, ...]

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Redactor":
        values = {(env.get(name) or "").strip() for name in KEY_VARIABLES}
        return cls(tuple(sorted((v for v in values if len(v) >= MIN_SECRET_LENGTH), key=len, reverse=True)))

    def scrub(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, REDACTED)
        for shape in _SHAPES:
            text = shape.sub(rf"\g<1>{REDACTED}", text)
        return text


class RedactingFormatter(logging.Formatter):
    """Scrubs each record as written, traceback included."""

    def __init__(self, fmt: str, redactor: Redactor) -> None:
        super().__init__(fmt)
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        return self._redactor.scrub(super().format(record))


def log_to(stream: TextIO, redactor: Redactor) -> None:
    """Send log records, warnings and uncaught errors to `stream`, scrubbed."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter(LOG_FORMAT, redactor))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    logging.captureWarnings(True)
    sys.excepthook = _log_uncaught


def _log_uncaught(kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
    logging.getLogger("openskydive_bridge").critical("The bridge stopped", exc_info=(kind, error, trace))
