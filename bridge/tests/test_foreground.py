import pytest

from openskydive_bridge import foreground
from openskydive_bridge.foreground import MacForeground, desktop_foreground


def test_off_macos_nothing_is_brought_back(monkeypatch):
    monkeypatch.setattr(foreground.sys, "platform", "linux")
    assert desktop_foreground() is None



def test_the_front_app_is_read_from_launch_services(monkeypatch):
    answers = {("front",): "ASN:0x0-0x1a01a:\n", ("info", "-only", "pid", "ASN:0x0-0x1a01a:"): '"pid"=4242\n',
               ("info", "-only", "bundleid", "ASN:0x0-0x1a01a:"): '"CFBundleIdentifier"="com.apple.Notes"\n'}
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: answers[args])
    assert MacForeground().front() == 4242


def test_openskydives_own_bar_in_front_is_not_an_app_to_type_into_or_bring_back(monkeypatch):
    answers = {("front",): "ASN:0x0-0x1b01b:\n", ("info", "-only", "pid", "ASN:0x0-0x1b01b:"): '"pid"=5151\n',
               ("info", "-only", "bundleid", "ASN:0x0-0x1b01b:"): f'"CFBundleIdentifier"="{foreground.OWN_BUNDLE_ID}"\n'}
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: answers[args])
    assert MacForeground().front() is None



@pytest.mark.parametrize("front", ["", "\n"])
def test_no_front_app_is_none(monkeypatch, front):
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: front)
    assert MacForeground().front() is None


def test_an_app_is_brought_back_by_opening_its_bundle(monkeypatch):
    answers = {("find", "pid=4242"): "ASN:0x0-0x1a01a-\"Notes\":\n",
               ("info", "-only", "bundlepath", 'ASN:0x0-0x1a01a-"Notes":'): '"LSBundlePath"="/System/Applications/Notes.app"\n'}
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: answers[args])
    opened = []

    def run(command, **kwargs):
        opened.append(command)
        return foreground.subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(foreground.subprocess, "run", run)
    assert MacForeground().bring_back(4242)
    assert opened == [["/usr/bin/open", "-a", "/System/Applications/Notes.app"]]


def test_an_app_that_has_quit_is_not_brought_back(monkeypatch):
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: "")
    assert not MacForeground().bring_back(4242)


def test_the_name_of_an_app_is_read_from_launch_services(monkeypatch):
    answers = {("find", "pid=4242"): "ASN:0x0-0x1a01a:\n",
               ("info", "-only", "name", "ASN:0x0-0x1a01a:"): '"LSDisplayName"="Notes"\n'}
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: answers[args])
    assert MacForeground().name(4242) == "Notes"


def test_an_app_that_has_quit_has_no_name(monkeypatch):
    monkeypatch.setattr(foreground, "_lsappinfo", lambda *args: "")
    assert MacForeground().name(4242) is None
