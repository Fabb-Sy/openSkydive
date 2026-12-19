"""The local eye (GUI-Owl-1.5-2B): off unless turned on, pinned files, loaded in the background, let go when idle."""

import hashlib
import threading
from pathlib import Path

import pytest

from openskydive_bridge import eye_model
from openskydive_bridge.eye_check import EyeNotReady
from openskydive_bridge.eye_model import (
    IDLE,
    MANIFEST as REAL_MANIFEST,
    REPO,
    REVISION,
    SWITCH,
    EyeOnDemand,
    choose,
    eye_folder,
)
from openskydive_bridge.locate_model import BackendError, NotNow, Unavailable
from openskydive_bridge.locate_weights import Pinned

CONTENT = {"model.safetensors": b"eye weights", "config.json": b'{"e": 1}'}
MANIFEST = {name: Pinned(len(data), hashlib.sha256(data).hexdigest()) for name, data in CONTENT.items()}


def snapshot(root: Path, content=None) -> dict:
    folder = root / f"models--{REPO.replace('/', '--')}" / "snapshots" / REVISION
    folder.mkdir(parents=True)
    for name, data in {**CONTENT, **(content or {})}.items():
        (folder / name).write_bytes(data)
    return {"HF_HUB_CACHE": str(root), "XDG_CACHE_HOME": str(root / "own"), SWITCH: "on"}


def pick(env, installed=lambda name: True, version=lambda name: "5.27.1", gpu=lambda: True):
    return choose(env, installed=installed, manifest=MANIFEST, version=version, gpu=gpu)


def test_the_files_are_pinned_to_one_revision_with_their_sizes_and_hashes():
    assert REPO == "mPLUG/GUI-Owl-1.5-2B-Instruct" and len(REVISION) == 40
    weights = REAL_MANIFEST["model.safetensors"]
    assert weights.size == 4_255_140_312 and len(weights.sha256) == 64
    assert {"config.json", "preprocessor_config.json", "tokenizer.json", "chat_template.json"} <= set(REAL_MANIFEST)


def test_it_is_off_unless_turned_on(tmp_path):
    env = snapshot(tmp_path)
    for value in (None, "", "off", "0", "maybe"):
        env = {**env, SWITCH: value} if value is not None else {k: v for k, v in env.items() if k != SWITCH}
        found = pick(env)
        assert isinstance(found, Unavailable) and SWITCH in found.reason
    assert isinstance(pick({**env, SWITCH: "on"}), EyeOnDemand)


def test_missing_or_wrong_files_say_where_to_get_them(tmp_path):
    env = {"HF_HUB_CACHE": str(tmp_path), SWITCH: "on"}
    found = pick(env)
    assert isinstance(found, Unavailable) and "docs/local-model.md" in found.reason and "4.3 GB" in found.reason
    env = snapshot(tmp_path / "b", {"config.json": b"other!!!!"})
    found = pick(env)
    assert isinstance(found, Unavailable) and REVISION[:8] in found.reason


def test_a_weights_folder_of_ones_own_is_taken(tmp_path):
    assert eye_folder({eye_model.WEIGHTS: str(tmp_path)}) == tmp_path


def test_it_needs_pytorch_and_a_gpu(tmp_path):
    env = snapshot(tmp_path)
    found = pick(env, installed=lambda name: name != "torch")
    assert isinstance(found, Unavailable) and "torch" in found.reason
    found = pick(env, gpu=lambda: False)
    assert isinstance(found, Unavailable) and "GPU" in found.reason
    found = pick(env, version=lambda name: "4.57.1")
    assert isinstance(found, Unavailable) and "transformers" in found.reason


class Backend:
    def __init__(self):
        self.closed = False

    def answer(self, image, question):
        return 0.9

    def close(self):
        self.closed = True


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def inline(function):
    function()


def test_it_is_not_ready_until_loaded_and_loads_in_the_background_once():
    loads = []
    backend = Backend()
    eye = EyeOnDemand("eye", lambda: loads.append(1) or backend, spawn=lambda f: None)
    assert not eye.ready()
    with pytest.raises(EyeNotReady):
        eye.answer(None, "q")
    eye = EyeOnDemand("eye", lambda: loads.append(1) or backend, spawn=inline)
    eye.start()
    eye.start()
    assert eye.ready() and loads == [1] and eye.answer(None, "q") == 0.9


def test_a_real_background_load_ends_ready():
    started = threading.Event()
    eye = EyeOnDemand("eye", lambda: started.set() or Backend())
    eye.start()
    assert started.wait(5)
    eye.wait_loaded(5)
    assert eye.ready()


def test_a_failed_load_is_kept_and_said_but_not_now_is_tried_again():
    calls = []

    def fails():
        calls.append(1)
        raise BackendError("the files are not the pinned ones")

    eye = EyeOnDemand("eye", fails, spawn=inline)
    eye.start()
    eye.start()
    assert not eye.ready() and eye.failed and "pinned" in eye.failed and calls == [1]
    answers = [NotNow("only 2 GB free"), Backend()]

    def later():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    eye = EyeOnDemand("eye", later, spawn=inline)
    eye.start()
    assert not eye.ready() and eye.failed is None
    eye.start()
    assert eye.ready()


def test_an_idle_eye_is_let_go_and_loaded_again_when_asked():
    clock = Clock()
    backends = []
    eye = EyeOnDemand("eye", lambda: backends.append(Backend()) or backends[-1], spawn=inline, clock=clock,
                      idle=600)
    eye.start()
    eye.answer(None, "q")
    clock.now += 599
    assert not eye.release_if_idle() and eye.ready()
    clock.now += 2
    assert eye.release_if_idle() and not eye.ready() and backends[0].closed
    eye.start()
    assert eye.ready() and len(backends) == 2


def test_a_task_that_starts_with_the_eye_loaded_keeps_it_from_being_let_go_at_once():
    """Started at a task's start 599 s after its last answer, the eye must not go 1 s into the task."""
    clock = Clock()
    backends = []
    eye = EyeOnDemand("eye", lambda: backends.append(Backend()) or backends[-1], spawn=inline, clock=clock,
                      idle=600)
    eye.start()
    eye.answer(None, "q")
    clock.now += 599
    eye.start()  # the next task starts: nothing to load, but it is in use again
    clock.now += 2
    assert not eye.release_if_idle() and eye.ready() and len(backends) == 1


def test_the_idle_time_has_a_default_and_can_be_set():
    assert IDLE == 600
    assert eye_model.idle_seconds({}) == 600 and eye_model.idle_seconds({eye_model.IDLE_SETTING: "30"}) == 30
    assert eye_model.idle_seconds({eye_model.IDLE_SETTING: "x"}) == 600


def test_the_answer_is_the_share_of_yes_against_no_in_the_next_token():
    from openskydive_bridge.eye_check import EyeError
    from openskydive_bridge.eye_torch import first_tokens, yes_share

    vocabulary = {"是": [5], "Yes": [6, 9], "yes": [6], " Yes": [7], "否": [8], "No": [10], "no": [11], " No": [12],
                  "不": [13]}
    assert first_tokens(lambda word: vocabulary[word], ("是", "Yes", "yes", " Yes")) == [5, 6, 7]
    probabilities = [0.0] * 16
    probabilities[5], probabilities[8], probabilities[3] = 0.6, 0.2, 0.2
    assert yes_share(probabilities, [5, 6, 7], [8, 10]) == pytest.approx(0.75)
    with pytest.raises(EyeError):
        yes_share([0.0] * 16, [5], [8])


def test_the_eye_never_runs_on_the_cpu_and_says_when_memory_is_short():
    from types import SimpleNamespace

    from openskydive_bridge.eye_torch import settings

    no_gpu = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False),
                             backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: False)))
    with pytest.raises(BackendError):
        settings({}, no_gpu)
    with pytest.raises(BackendError, match="CPU"):
        settings({"OPENSKYDIVE_LOCATE_DEVICE": "cpu"}, no_gpu)
    mps = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False),
                          backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)))
    with pytest.raises(NotNow, match="eye needs"):
        settings({}, mps, system=lambda: 2_000_000_000)
    assert settings({}, mps, system=lambda: None).device == "mps"


def test_an_eye_let_go_while_asked_says_so():
    from types import SimpleNamespace

    from openskydive_bridge.eye_torch import GuiOwlTorch

    owl = GuiOwlTorch.__new__(GuiOwlTorch)
    owl.torch, owl.model, owl._lock = SimpleNamespace(inference_mode=lambda: threading.Lock()), None, threading.Lock()
    owl.processor = SimpleNamespace(apply_chat_template=lambda *args, **kwargs: "text")
    with pytest.raises(EyeNotReady):
        owl.answer(SimpleNamespace(convert=lambda mode: None), "q")


def test_an_eye_that_stops_answering_is_marked_failed_so_stuck_threads_do_not_pile_up():
    eye = EyeOnDemand("eye", Backend, spawn=inline)
    eye.start()
    eye.timed_out()
    assert eye.ready() and eye.failed is None
    eye.answer(None, "q")  # an answer in between starts the count again
    eye.timed_out()
    eye.timed_out()
    assert not eye.ready() and eye.failed and "stopped answering" in eye.failed


async def test_a_load_that_fails_on_a_hash_never_tells_the_model_where_the_weights_are(tmp_path):
    """The reason a load failed names the local weights folder; only the bridge's log may hold it."""
    import time

    from openskydive_bridge.eye_check import UNKNOWN, eye_verdict

    env = snapshot(tmp_path, {"model.safetensors": b"eye weightX"})  # the pinned size, another hash
    eye = pick(env)
    eye.start()
    deadline = time.monotonic() + 5
    while eye.failed is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert eye.failed and "pinned" in eye.failed  # the bridge's log says why, folder and all

    seen = await eye_verdict(eye, None, "Chrome", (0, 0, 100, 40), "ticked", after=0.0)
    assert seen.state == UNKNOWN and "cannot run" in seen.detail
    assert str(tmp_path) not in seen.detail and "/" not in seen.detail
