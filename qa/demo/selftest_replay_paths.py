import unittest

from replay_paths import docs_only


class Paths(unittest.TestCase):
    def test_docs(self):
        self.assertTrue(docs_only([b"README.md", b"qa/demo/README.md"], 2))

    def test_mixed(self):
        for path in (b".github/workflows/tests.yml", b"scripts/setup-agent.sh", b"bridge/tests/test_gate.py",
                     b"qa/demo/cassettes/form.jsonl", b"docs/tool.py", b"scripts/linux-packages.txt"):
            self.assertFalse(docs_only([b"README.md", path], 2))

    def test_incomplete(self):
        self.assertFalse(docs_only([], 0))
        self.assertFalse(docs_only([b"README.md"], 2))


if __name__ == "__main__":
    unittest.main()
