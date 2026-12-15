import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "native" / "dist" / "SkydiveCapture.app" / "Contents" / "MacOS" / "skydive-capture"
FLIPWIN = ROOT / "native" / ".build" / "release" / "skydive-flipwin"


@pytest.fixture(scope="session")
def helper() -> Path:
    """Build the native helper once per test session (skips where Swift is unavailable)."""
    if os.environ.get("OPENSKYDIVE_CAPTURE_HELPER"):
        return Path(os.environ["OPENSKYDIVE_CAPTURE_HELPER"])
    if shutil.which("swift") is None:
        pytest.skip("swift toolchain not available")
    subprocess.run([str(ROOT / "native" / "build.sh")], check=True, capture_output=True)
    return HELPER
