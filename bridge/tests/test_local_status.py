from openskydive_bridge import local_status
from openskydive_bridge.local_status import status, watch_unavailable, without_paths
from openskydive_bridge.locate_model import Unavailable

READABLE = lambda: 5.0  # noqa: E731 - the desktop's idle time, readable
JIUWEN = {"OPENSKYDIVE_AGENT": "jiuwen"}
BACKEND = object()  # a backend that is there (not loaded: status never loads it)


def test_no_backend_says_why_and_leaves_out_the_folder() -> None:
    missing = Unavailable("the model's files are not on this machine (missing model.safetensors in "
                          "/Users/someone/.cache/huggingface/hub/models--x/snapshots/8f87); download them as "
                          "docs/local-model.md says: https://github.com/ThinkFlowLab/openSkydive/blob/main/docs/local-model.md")
    found = status(JIUWEN, "darwin", backend=missing)
    assert found == {"agent": True, "locate": False, "watch_and_click": False, "stream": None,
                     "reason": "the model's files are not on this machine (missing model.safetensors in …/8f87); "
                               "download them as docs/local-model.md says: "
                               "https://github.com/ThinkFlowLab/openSkydive/blob/main/docs/local-model.md"}
    assert "someone" not in found["reason"]


def test_everything_there_offers_both_tools() -> None:
    assert status(JIUWEN, "darwin", backend=BACKEND, idle=READABLE, stream=None) == {
        "agent": True, "locate": True, "watch_and_click": True, "reason": None, "stream": None}


def test_without_the_screen_stream_says_why_without_its_folder() -> None:
    found = status(JIUWEN, "win32", backend=BACKEND, idle=READABLE,
                   stream=r"the screen stream helper is not built (C:\Users\someone\osk\screen-stream-win\helper.exe); "
                          "run scripts/build-helper.ps1")
    assert found["watch_and_click"] is True
    assert found["stream"] == r"the screen stream helper is not built (…\helper.exe); run scripts/build-helper.ps1"


def test_linux_without_text_recognition_offers_locate_only(monkeypatch) -> None:
    monkeypatch.setattr(local_status.screen_text, "unavailable", lambda system=None: "RapidOCR is not installed")
    found = status(JIUWEN, "linux", backend=BACKEND, recognizes=False, idle=READABLE, stream=None)
    assert (found["locate"], found["watch_and_click"]) == (True, False)
    assert found["reason"] == "the driver has no text recognition here, and RapidOCR is not installed"


def test_the_cpu_and_an_unreadable_idle_time_are_the_reasons_local_tools_gives() -> None:
    assert watch_unavailable({"OPENSKYDIVE_LOCATE_DEVICE": "cpu"}, "darwin", True, READABLE) == local_status.ON_CPU
    assert watch_unavailable({}, "darwin", True, None) == local_status.NO_IDLE
    assert watch_unavailable({}, "win32", False, READABLE) is None  # the driver reads the text there


def test_another_agent_is_said() -> None:
    assert status({}, "darwin", backend=BACKEND, idle=READABLE, stream=None)["agent"] is False


def test_paths_are_cut_but_urls_and_home_relative_ones_stay() -> None:
    assert without_paths("in /usr/lib/openSkydive/bridge/runtime/bin/python3 now") == "in …/python3 now"
    assert without_paths("see https://huggingface.co/microsoft/x") == "see https://huggingface.co/microsoft/x"
    assert without_paths("in ~/.cache/openskydive/locate") == "in ~/.cache/openskydive/locate"
    assert without_paths(r"at D:\apps\openSkydive\bridge") == r"at …\bridge"
    assert without_paths("on darwin/arm64") == "on darwin/arm64"
