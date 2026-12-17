"""Walks a small package tree, as scripts/check_runtime.py walks the packages the app runs its code from."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "bridge")]

from check_runtime import import_failures  # noqa: E402  scripts/ and bridge/ are on no other path

TREE = {
    "__init__.py": "",
    "good.py": "VALUE = 1\n",
    "broken.py": "import a_module_this_runtime_lacks\n",
    "__main__.py": "raise SystemExit('the entry point ran')\n",
    "sub/__init__.py": "",
    "sub/deep.py": "raise ImportError('deep needs a library this runtime lacks')\n",
    "sub/fine.py": "",
    "lost/__init__.py": "raise ModuleNotFoundError(\"No module named 'gone'\")\n",
    "lost/child.py": "",
}


class ImportFailures(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, text in TREE.items():
            path = Path(folder.name, "walked_tree", name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        sys.path.insert(0, folder.name)
        self.addCleanup(sys.path.remove, folder.name)
        self.addCleanup(self.forget_tree)

    @staticmethod
    def forget_tree() -> None:
        for name in [name for name in sys.modules if name.split(".")[0] == "walked_tree"]:
            del sys.modules[name]

    def test_each_module_that_does_not_import_is_named_with_its_error(self) -> None:
        self.assertEqual(import_failures(("walked_tree",)), {
            "walked_tree.broken": "ModuleNotFoundError: No module named 'a_module_this_runtime_lacks'",
            "walked_tree.sub.deep": "ImportError: deep needs a library this runtime lacks",
            "walked_tree.lost": "ModuleNotFoundError: No module named 'gone'",
        })

    def test_the_modules_that_import_are_loaded(self) -> None:
        import_failures(("walked_tree",))
        self.assertTrue({"walked_tree.good", "walked_tree.sub.fine"} <= sys.modules.keys())

    def test_a_package_that_is_not_there_is_named(self) -> None:
        self.assertEqual(import_failures(("walked_tree_absent",)),
                         {"walked_tree_absent": "ModuleNotFoundError: No module named 'walked_tree_absent'"})


if __name__ == "__main__":
    unittest.main()
