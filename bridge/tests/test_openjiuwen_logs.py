import io
import logging
import sys

import pytest

openjiuwen_logging = pytest.importorskip("openjiuwen.core.common.logging")

from openskydive_bridge.real_agent import send_openjiuwen_logs_to_root  # noqa: E402
from openskydive_bridge.redact import REDACTED, Redactor, scrub_stderr  # noqa: E402

KEY = "or-v1-3f9c2a7be41d90"


def test_openjiuwen_logs_reach_only_the_scrubbed_stderr(monkeypatch, tmp_path):
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    stderr = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stderr)
    monkeypatch.setattr(sys, "stdout", stderr)
    monkeypatch.chdir(tmp_path)
    try:
        scrub_stderr(Redactor.from_env({"OPENROUTER_API_KEY": KEY}))
        send_openjiuwen_logs_to_root()
        openjiuwen_logging.llm_logger.error(f"model call failed with key {KEY}")
        openjiuwen_logging.logger.error(f"run failed with key {KEY}")
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
    assert KEY not in stderr.getvalue()
    assert stderr.getvalue().count(f"failed with key {REDACTED}") == 2
    assert list(tmp_path.rglob("*")) == []
