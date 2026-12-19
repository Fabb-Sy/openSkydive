"""The local eye: whether it runs here, its pinned files, and loading it when first needed and letting it go.

The eye is GUI-Owl-1.5-2B-Instruct (mPLUG, MIT licence, about 4.3 GB in bfloat16): a second local model beside
the hand (GUI-Actor-2B, ``locate_model``), used only by ``run_plan``'s ``looks`` check (``eye_check``) for the
three yes-or-no questions it was measured to answer right. The hand is unchanged.

* **Off unless turned on**: ``OPENSKYDIVE_EYE=on``. It has been measured on a GB10 (CUDA, transformers 5.27.1),
  not yet on a real desktop run, so it is not on by default.
* **PyTorch on a GPU only** (CUDA, or Apple's MPS, which has not been measured), the same packages as the hand's
  PyTorch backend (``locate_model``); never on the CPU. The device follows ``OPENSKYDIVE_LOCATE_DEVICE``.
* **Pinned files, never downloaded here**: ``REPO`` at ``REVISION``, each file checked by size and SHA-256 before
  it loads and staged in a folder of its own (``locate_weights``), as the hand's are. ``docs/local-model.md``
  gives the download command; ``OPENSKYDIVE_EYE_WEIGHTS`` names a folder of one's own instead of the Hugging
  Face cache.
* **Loaded in the background when first needed** (about 25-30 s on the GB10), or when the agent is built with
  ``OPENSKYDIVE_EYE_PRELOAD=1``. Until it is ready a ``looks`` check cannot tell, and the plan goes back to the
  model: nothing waits for the load.
* **Let go when idle**: after ``OPENSKYDIVE_EYE_IDLE`` seconds (default 600) with no question, so the memory goes
  back to the hand alone (4.5 GB with the hand, 8.75 GB with both, measured on the GB10).

Measured on the GB10 (12-19): with the eye loaded but not asked, the hand's look takes as long as alone (67 ms);
asked while the hand clicks, it slows the hand to 116 ms. The eye is asked only in a ``run_plan`` check, and the
agent's tools run one at a time, so it is never asked during ``watch_and_click``'s clicks.
"""

import logging
import threading
import time
from pathlib import Path
from typing import Callable, Mapping

from . import locate_weights
from .eye_check import EyeNotReady
from .locate_model import (
    BackendError,
    NotNow,
    Unavailable,
    _installed,
    _out_of_memory,
    _version,
    _why_not_transformers,
    gpu_present,
)
from .locate_weights import Pinned, Source

SWITCH = "OPENSKYDIVE_EYE"
WEIGHTS = "OPENSKYDIVE_EYE_WEIGHTS"
PRELOAD = "OPENSKYDIVE_EYE_PRELOAD"
IDLE_SETTING = "OPENSKYDIVE_EYE_IDLE"
IDLE = 600
STUCK = 2  # answers in a row past eye_check.ANSWER_TIMEOUT after which the eye is taken as failed

REPO = "mPLUG/GUI-Owl-1.5-2B-Instruct"
REVISION = "528ceaec795bbfbe6103bd79e03db849feadfb24"
DOCS = "https://github.com/ThinkFlowLab/openSkydive/blob/main/docs/local-model.md#the-eye-optional"
SOURCE = Source(REPO, REVISION, DOCS, "about 4.3 GB")

# What the backend loads, as revision 528ceaec has it (sizes and SHA-256 of each file's content). The weights'
# hash is the one the Hugging Face hub gives for its LFS object; the small files were hashed after download.
MANIFEST: Mapping[str, Pinned] = {
    "model.safetensors": Pinned(4255140312, "f6847dd4ded9506962f75dbc254346d16bb8173fec3a16b31088ded0eb439186"),
    "config.json": Pinned(1499, "28a01cf71e5748f754f5d84b65e6761da4d5ee951f951a2a13a1b97e60d18ee5"),
    "generation_config.json": Pinned(214, "29d2f9cebb08e5a8d0312d42f20018c4cda80dc3f53feb0989f6fabe0319eed9"),
    "preprocessor_config.json": Pinned(390, "27225450ac9c6529872ee1924fcb0962ff5634834f817040f444118116f4e516"),
    "video_preprocessor_config.json": Pinned(386, "f38c890c32e0c037969b33be7693b2a51464695378b223418db5262a6da43fa0"),
    "chat_template.json": Pinned(5499, "5c72a170d2a4a1a3bc5adad2e689ae28138a9700e5b8c96c0266331e86c0acce"),
    "tokenizer.json": Pinned(7032403, "a5d85b6dcc535e6b93115a9ef287e6132fdbf30270da6218194ba742261173c7"),
    "tokenizer_config.json": Pinned(10868, "c2da771801886ad9ae98181793ffd3dfb7f1af30f6f7c6a4e15d7dbba52e2399"),
    "vocab.json": Pinned(2776833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"),
    "merges.txt": Pinned(1671839, "599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3"),
}

_LOG = logging.getLogger(__name__)


def eye_folder(env: Mapping[str, str]) -> Path:
    if env.get(WEIGHTS):
        return Path(env[WEIGHTS]).expanduser()
    return locate_weights.hub_cache(env) / f"models--{REPO.replace('/', '--')}" / "snapshots" / REVISION


def idle_seconds(env: Mapping[str, str]) -> float:
    value = (env.get(IDLE_SETTING) or "").strip()
    try:
        seconds = float(value)
    except ValueError:
        return IDLE
    return seconds if seconds > 0 else IDLE


def _own_cache(env: Mapping[str, str]) -> Path:
    return locate_weights.own_cache(env).parent / "eye"


def choose(
    env: Mapping[str, str],
    *,
    installed: Callable[[str], bool] = _installed,
    manifest: Mapping[str, Pinned] = MANIFEST,
    version: Callable[[str], str | None] = _version,
    gpu: Callable[[], bool] | None = None,
) -> "EyeOnDemand | Unavailable":
    """The eye, not yet loaded, or why there is none here."""
    if (env.get(SWITCH) or "").strip().lower() not in ("on", "1", "true", "yes"):
        return Unavailable(f"the local eye is off; {SWITCH}=on turns it on")
    needed = {"torch": "torch", "torchvision": "torchvision", "transformers": "transformers",
              "safetensors": "safetensors", "PIL": "Pillow"}
    missing = [package for module, package in needed.items() if not installed(module)]
    if missing:
        return Unavailable(f"PyTorch is not installed ({', '.join(missing)} missing)")
    why = _why_not_transformers(version("transformers"))
    if why is not None:
        return Unavailable(why)
    if not (gpu() if gpu is not None else gpu_present()):
        return Unavailable("the local eye runs only on a GPU (CUDA or Apple's MPS), and none was found")
    folder = eye_folder(env)
    why = locate_weights.present(folder, manifest, SOURCE)
    if why is not None:
        return Unavailable(why)
    return EyeOnDemand("gui-owl-1.5-2b-torch", lambda: _load(folder, env, manifest), idle=idle_seconds(env))


def _load(folder: Path, env: Mapping[str, str], manifest: Mapping[str, Pinned]):
    cache = _own_cache(env)
    try:
        files = locate_weights.verify(folder, cache / "verified.json", manifest, SOURCE)
        staged = locate_weights.stage(files, cache / "staged" / REVISION)
    except locate_weights.WeightsError as error:
        raise BackendError(str(error)) from error
    import torch

    from .eye_torch import GuiOwlTorch, settings

    return GuiOwlTorch(staged, settings(env, torch), torch)


def _thread(function: Callable[[], None]) -> None:
    threading.Thread(target=function, name="eye-load", daemon=True).start()


class EyeOnDemand:
    """The eye, loaded in the background at ``start``, once however often started, and let go when idle.

    A failed load is kept (``failed``) and not tried again, except ``NotNow`` (too little free memory now).
    ``answer`` never loads: before the load ends it raises ``EyeNotReady``.
    """

    def __init__(self, name: str, load: Callable[[], object], *, idle: float = IDLE,
                 clock: Callable[[], float] = time.monotonic, spawn: Callable[[Callable[[], None]], None] = _thread):
        self.name = name
        self.failed: str | None = None
        self.load_ms: float | None = None
        self._load, self._idle, self._clock, self._spawn = load, idle, clock, spawn
        self._backend = None
        self._loading = False
        self._used = clock()
        self._lock = threading.Lock()
        self._loaded = threading.Event()
        self._timer: threading.Timer | None = None
        self._late = 0  # answers in a row that did not come in time

    def ready(self) -> bool:
        return self._backend is not None and self.failed is None

    def timed_out(self) -> None:
        """An answer did not come in time; its thread may still run. After STUCK in a row the eye is failed, so
        no more questions queue behind a stuck pass."""
        with self._lock:
            self._late += 1
            if self._late >= STUCK and self.failed is None:
                self.failed = f"the local eye stopped answering ({self._late} answers in a row took too long)"
                _LOG.warning("%s", self.failed)

    def start(self) -> None:
        with self._lock:
            if self._backend is not None or self._loading or self.failed is not None:
                return
            self._loading = True
        self._spawn(self._load_now)

    def wait_loaded(self, timeout: float) -> bool:
        return self._loaded.wait(timeout)

    def _load_now(self) -> None:
        started = self._clock()
        backend, failed = None, None
        try:
            backend = self._load()
        except NotNow as error:
            _LOG.info("The local eye cannot load now: %s", error)
        except BackendError as error:
            failed = str(error)
        except Exception as error:  # noqa: BLE001 - any failure to load ends here, said in one line
            if not _out_of_memory(error):
                failed = f"loading the eye failed: {type(error).__name__}: {' '.join(str(error).split())[:200]}"
        with self._lock:
            self._loading = False
            self._backend, self.failed = backend, failed
            self._used = self._clock()
        if backend is not None:
            self.load_ms = round((self._clock() - started) * 1000, 1)
            _LOG.info("Loaded the local eye %s in %.0f ms", self.name, self.load_ms)
            self._loaded.set()
            self._schedule()
        elif failed:
            _LOG.warning("The local eye cannot run: %s", failed)

    def answer(self, image, question: str) -> float:
        backend = self._backend
        if backend is None:
            raise EyeNotReady("the local eye is not loaded")
        self._used = self._clock()
        answer = backend.answer(image, question)
        self._late = 0
        return answer

    def release_if_idle(self) -> bool:
        """Let the model go if it was not asked for ``idle`` seconds; whether it was let go."""
        with self._lock:
            backend = self._backend
            if backend is None or self._clock() - self._used < self._idle:
                return False
            self._backend = None
            self._loaded.clear()
        close = getattr(backend, "close", None)
        if close is not None:
            close()
        _LOG.info("Let the local eye go after %.0f s idle", self._idle)
        return True

    def _schedule(self) -> None:
        def check() -> None:
            if not self.release_if_idle() and self._backend is not None:
                self._schedule()

        timer = threading.Timer(max(1.0, self._idle - (self._clock() - self._used)), check)
        timer.daemon = True
        self._timer = timer
        timer.start()


def preload(env: Mapping[str, str], eye) -> bool:
    """With ``OPENSKYDIVE_EYE_PRELOAD=1``, start loading the eye now; whether it was started."""
    if (env.get(PRELOAD) or "").strip() != "1" or not isinstance(eye, EyeOnDemand):
        return False
    eye.start()
    return True
