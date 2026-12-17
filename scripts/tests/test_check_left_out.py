"""Runs scripts/check_left_out.py on a small fake site-packages folder, with the bridge's walked and call-time packages."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
SCRIPT = SCRIPTS / "check_left_out.py"
BRIDGE = SCRIPTS.parent / "bridge"


def install(site: Path, name: str, requires: list[str], files: list[str]) -> None:
    """Writes the dist-info a wheel installer leaves: METADATA with its requirements and a RECORD of its files."""
    info = site / f"{name.replace('-', '_')}-1.0.dist-info"
    info.mkdir(parents=True)
    lines = ["Metadata-Version: 2.1", f"Name: {name}", "Version: 1.0"] + [f"Requires-Dist: {r}" for r in requires]
    (info / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")
    record = files + [f"{info.name}/METADATA", f"{info.name}/RECORD"]
    (info / "RECORD").write_text("".join(f"{file},,\n" for file in record), encoding="utf-8")


def uninstall(site: Path, name: str) -> None:
    info = site / f"{name}-1.0.dist-info"
    for file in info.iterdir():
        file.unlink()
    info.rmdir()


class CheckLeftOut(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.site = self.root / "site-packages"
        # The app's own distribution, as computer-use installs it, and the call-time packages' distributions.
        install(self.site, "openjiuwen-computeruse", ["mcp<2,>=1.30; extra == \"agent\"", "prompt-toolkit<4,>=3.0.51; extra == \"agent\""],
                ["computer_use/__init__.py", "computer_use_agent/__init__.py", "computer_use_mcp/__init__.py",
                 "computer_use_native_tools/native.py", "../../Scripts/computer-use.exe"])
        install(self.site, "anthropic", [], ["anthropic/__init__.py"])
        install(self.site, "httpcore", [], ["httpcore/__init__.py"])
        install(self.site, "mcp", ["pyjwt[crypto]>=2.10.1"], ["mcp/__init__.py"])

    def check(self, listed: str) -> subprocess.CompletedProcess[str]:
        listing = self.root / "left-out.txt"
        listing.write_text(textwrap.dedent(listed).lstrip(), encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(BRIDGE))
        return subprocess.run([sys.executable, "-B", "-s", str(SCRIPT), str(listing), str(self.site)],
                              capture_output=True, text=True, env=env)

    def test_a_clean_tree_passes(self) -> None:
        result = self.check("""
            # Plotting.
            matplotlib
            jeepney  # Linux only: never installed here.
            """)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2 distributions", result.stdout)

    def test_a_listed_distribution_still_installed_fails_and_is_named(self) -> None:
        install(self.site, "matplotlib", [], ["matplotlib/__init__.py"])
        result = self.check("matplotlib\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("matplotlib", result.stderr)

    def test_a_distribution_named_unlike_its_import_is_found_by_its_distribution_name(self) -> None:
        # PyJWT installs the module jwt; the list names distributions, spelled any way pip accepts.
        install(self.site, "PyJWT", [], ["jwt/__init__.py"])
        result = self.check("pyjwt\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PyJWT", result.stderr)

    def test_a_requirement_of_the_apps_own_distribution_fails(self) -> None:
        result = self.check("prompt_toolkit\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("prompt_toolkit", result.stderr)
        self.assertIn("openjiuwen-computeruse", result.stderr)

    def test_a_call_time_package_left_out_fails(self) -> None:
        # After the uninstall the listed distribution is gone, so the import has no distribution left.
        uninstall(self.site, "anthropic")
        result = self.check("anthropic\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("anthropic", result.stderr)

    def test_a_call_time_package_is_found_by_its_import_name(self) -> None:
        # The module httpcore installed by a distribution of another name still counts as provided.
        uninstall(self.site, "httpcore")
        install(self.site, "httpcore-fork", [], ["httpcore/__init__.py"])
        result = self.check("matplotlib\n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_call_time_package_provider_on_the_list_fails_before_it_is_removed(self) -> None:
        uninstall(self.site, "httpcore")
        install(self.site, "httpcore-fork", [], ["httpcore/__init__.py"])
        result = self.check("httpcore-fork\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("httpcore-fork provides httpcore", result.stderr)


if __name__ == "__main__":
    unittest.main()
