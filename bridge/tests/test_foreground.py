import pytest

from openskydive_bridge import foreground
from openskydive_bridge.foreground import MacForeground, desktop_foreground


def test_off_macos_nothing_is_brought_back(monkeypatch):
    monkeypatch.setattr(foreground.sys, "platform", "linux")
    assert desktop_foreground() is None


@pytest.mark.skipif(foreground.sys.platform != "darwin", reason="reads Launch Services")
def test_the_front_app_is_read_from_launch_services(monkeypatch):
    answers = {("front",): "ASN:0x0-0x1a01a:\n", ("info", "-only", "pid", "ASN:0x0-0x1a01a:"): '"pid"=4242\n'}
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: answers[args])
    assert MacForeground().front() == 4242


@pytest.mark.skipif(foreground.sys.platform != "darwin", reason="reads Launch Services")
@pytest.mark.parametrize("front", ["", "\n"])
def test_no_front_app_is_none(monkeypatch, front):
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: front)
    assert MacForeground().front() is None
