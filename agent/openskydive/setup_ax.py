"""``openskydive setup ax-reader``: build the driver SDK's accessibility-tree reader once.

The SDK compiles its tree reader (``_ax_read``, Rust) at install time and skips it when Rust is
missing; ``app.read(view="tree")`` then reports "Tree: unavailable". Reinstalling the SDK with Rust
also changes its driver runtime (``~/.computer-use/runtime/<hash>``), which loses the driver's
Accessibility grant. This builds the same pinned SDK in a throw-away environment with Rust and keeps
only the reader module, in ``~/Library/Caches/openskydive/ax-read``, where
:class:`openskydive.executor.driver.CuaDriver` picks it up. The driver runtime is untouched.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from openskydive.executor.driver import AX_READ_CACHE

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def sdk_requirement() -> str:
    m = re.search(r'"(openjiuwen-computeruse @ [^"]+)"', PYPROJECT.read_text())
    if not m:
        raise SystemExit("cannot find the openjiuwen-computeruse requirement in pyproject.toml")
    return m.group(1)


def rust_path() -> str:
    """PATH with a Rust 1.85.1 toolchain first (the SDK's pinned version), if rustup has it."""
    tc = sorted(glob.glob(os.path.expanduser("~/.rustup/toolchains/1.85.1-*/bin")))
    path = os.environ.get("PATH", "")
    if tc:
        return tc[0] + os.pathsep + path
    if shutil.which("cargo"):
        return path
    raise SystemExit("Rust is needed once to build the reader: install rustup, then `rustup toolchain install 1.85.1`")


def main() -> int:
    req = sdk_requirement()
    env = dict(os.environ, PATH=rust_path())
    py = f"{sys.version_info.major}.{sys.version_info.minor}"
    with tempfile.TemporaryDirectory() as tmp:
        venv = Path(tmp) / "venv"
        subprocess.run(["uv", "venv", "-q", "--python", py, str(venv)], check=True, env=env)
        print(f"building {req} with Rust (a few minutes)...", flush=True)
        subprocess.run(["uv", "pip", "install", "-q", "--python", str(venv / "bin" / "python"), "--no-cache",
                        "--no-deps", req], check=True, env=env)
        built = glob.glob(str(venv / "lib" / "python*" / "site-packages" / "computer_use" / "interaction" / "read"
                              / "accessibility" / "_ax_read*.so"))
        if not built:
            raise SystemExit("the build produced no _ax_read module")
        os.makedirs(AX_READ_CACHE, exist_ok=True)
        for f in built:
            shutil.copy2(f, AX_READ_CACHE)
            print(Path(AX_READ_CACHE) / Path(f).name)
    return 0
