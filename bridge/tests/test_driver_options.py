"""driver_options: the bridge reads the installed driver's source for patch 0002's options before it uses them."""

import logging
from pathlib import Path

from openskydive_bridge import driver_options

REAL_SUPPORTED = driver_options.supported  # before conftest's stand-in

PATCHED = '''
class Computer:
    @synchronous
    def click(self, options=None, *, at=None, target=None, observe="default"):
        pass

class App:
    def read(self, *, view="tree", full=False, window=None, visual="never", settle="default"):
        pass
'''


def test_a_patched_driver_takes_both_options(tmp_path: Path):
    source = tmp_path / "computer.py"
    source.write_text(PATCHED)
    assert driver_options.takes_options(source)


def test_an_unpatched_driver_or_one_with_half_the_patch_takes_neither(tmp_path: Path):
    source = tmp_path / "computer.py"
    for text in (PATCHED.replace(', observe="default"', ""), PATCHED.replace(', settle="default"', ""),
                 # the options on another class or method do not count
                 PATCHED.replace("class App", "class Element").replace("def click", "def tap"), "not python (",
                 ""):
        source.write_text(text)
        assert not driver_options.takes_options(source), text
    assert not driver_options.takes_options(None)
    assert not driver_options.takes_options(tmp_path / "missing.py")


def test_without_the_driver_installed_it_says_once_to_run_setup_again(monkeypatch, caplog):
    monkeypatch.setattr(driver_options, "_source", lambda: None)
    monkeypatch.setattr(driver_options, "supported", REAL_SUPPORTED)
    driver_options.supported.cache_clear()
    try:
        with caplog.at_level(logging.WARNING):
            assert driver_options.supported() is False
            assert driver_options.supported() is False
    finally:
        driver_options.supported.cache_clear()
    assert [r.getMessage() for r in caplog.records].count(driver_options.UNPATCHED) == 1
    assert "Run the setup again" in driver_options.UNPATCHED
