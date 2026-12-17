"""Runs scripts/check_pr_text.py on pull request events, as the pr-text job does."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_pr_text.py"
TEMPLATE = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
TITLE = "[Fix] Grey out the mic and say so when voice is not available"
HEADINGS = re.findall(r"(?m)^## (.+)$", TEMPLATE)
READ_LINE = "- [x] I read every line of the diff, including lines an AI tool wrote. AI tools used: none"
TESTS_LINE = "- [ ] `scripts/test.sh` passes on my machine."


def filled() -> str:
    """The repository's own template with every section answered, as a careful author leaves it."""
    text = re.sub(r"(?s)<!--.*?-->", "", TEMPLATE)
    text = re.sub(r"(?m)^(## .+)$", r"\1\n\nIt does one thing.", text)
    text = text.replace("- [ ] I read", "- [x] I read")
    return re.sub(r"(?m)(AI tools used:)\s*$", r"\1 none", text)


class Checked(unittest.TestCase):
    def check(self, title: str, body: object, author: str, draft: bool) -> subprocess.CompletedProcess:
        folder = Path(tempfile.mkdtemp(prefix="pr-text-"))
        event = folder / "event.json"
        pull = {"title": title, "body": body, "draft": draft, "user": {"login": "someone", "type": author}}
        event.write_text(json.dumps({"action": "opened", "pull_request": pull}), encoding="utf-8")
        return subprocess.run([sys.executable, "-I", str(SCRIPT), str(event)], capture_output=True, text=True)

    def problems(self, title: str, body: object) -> list:
        result = self.check(title, body, "User", False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        return [line for line in result.stdout.splitlines() if re.match(r"\d+\. ", line)]

    def passes(self, title: str, body: object) -> None:
        result = self.check(title, body, "User", False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class AFilledTemplate(Checked):
    def test_passes_with_the_tests_box_left_open(self):
        self.assertIn(TESTS_LINE, filled())
        self.passes(TITLE, filled())

    def test_passes_with_windows_line_endings(self):
        self.passes(TITLE, filled().replace("\n", "\r\n"))

    def test_passes_without_the_tests_line_and_with_a_tool_named(self):
        body = filled().replace(TESTS_LINE, "").replace("used: none", "used: Muse, for the test")
        self.passes(TITLE, body)

    def test_every_title_prefix_passes(self):
        for prefix in ("[Fix]", "[Feat]", "[Docs]", "[CI]", "[Chore]"):
            self.passes(f"{prefix} Say what changes", filled())


class TheTitle(Checked):
    def test_another_grammar_is_one_problem_that_names_the_prefixes(self):
        for title in ("fix: grey out the mic", "Grey out the mic", "[Fix]", "[Fix]Grey out the mic", "[Bug] Grey out the mic"):
            found = self.problems(title, filled())
            self.assertEqual(len(found), 1, found)
            self.assertIn("[Fix], [Feat], [Docs], [CI] or [Chore]", found[0])

    def test_the_title_s_own_words_are_never_printed(self):
        result = self.check("::error::shown as an annotation", filled(), "User", False)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("::error::", result.stdout + result.stderr)


class TheSections(Checked):
    def test_a_heading_that_was_removed_is_named(self):
        body = filled().replace("## Not in this PR\n\nIt does one thing.", "")
        found = self.problems(TITLE, body)
        self.assertEqual(len(found), 1, found)
        self.assertIn('"Not in this PR" is missing', found[0])

    def test_the_untouched_template_names_every_section_and_the_checklist(self):
        found = self.problems(TITLE, TEMPLATE)
        for heading in HEADINGS:
            self.assertTrue(any(f'"{heading}" is not filled in' in line for line in found), (heading, found))
        self.assertEqual(len(found), len(HEADINGS) + 2, found)

    def test_a_section_left_with_only_the_template_s_own_bullets_is_not_filled_in(self):
        body = filled().replace("## How I checked it\n\nIt does one thing.", "## How I checked it")
        found = self.problems(TITLE, body)
        self.assertEqual(len(found), 1, found)
        self.assertIn('"How I checked it" is not filled in', found[0])

    def test_a_checklist_under_the_last_heading_is_not_its_answer(self):
        last = HEADINGS[-1]
        body = filled().replace(f"## {last}\n\nIt does one thing.", f"## {last}")
        found = self.problems(TITLE, body)
        self.assertEqual(len(found), 1, found)
        self.assertIn(f'"{last}" is not filled in', found[0])

    def test_no_description_at_all_is_reported_and_does_not_crash(self):
        for body in (None, ""):
            found = self.problems(TITLE, body)
            self.assertEqual(len(found), len(HEADINGS) + 2, found)


class TheChecklist(Checked):
    def test_the_ai_tools_part_cut_from_the_line_is_asked_for(self):
        body = filled().replace(READ_LINE, "- [x] I read every line of the diff.")
        found = self.problems(TITLE, body)
        self.assertEqual(len(found), 1, found)
        self.assertIn("AI tools used:", found[0])

    def test_ai_tools_answered_only_by_the_template_s_comment_is_asked_for(self):
        body = filled().replace("used: none", "used: <!-- none, or which and for what -->")
        found = self.problems(TITLE, body)
        self.assertEqual(len(found), 1, found)
        self.assertIn("AI tools used:", found[0])

    def test_the_read_line_must_be_ticked(self):
        found = self.problems(TITLE, filled().replace("- [x] I read", "- [ ] I read"))
        self.assertEqual(len(found), 1, found)
        self.assertIn('tick "I read every line of the diff"', found[0])

    def test_a_capital_x_is_a_tick(self):
        self.passes(TITLE, filled().replace("- [x] I read", "- [X] I read"))

    def test_both_lines_deleted_are_two_problems(self):
        body = filled().replace(READ_LINE, "").replace(TESTS_LINE, "")
        found = self.problems(TITLE, body)
        self.assertEqual(len(found), 2, found)
        self.assertIn("I read every line of the diff", found[0])
        self.assertIn("AI tools used:", found[1])

    def test_the_read_line_written_as_a_plain_sentence_is_not_a_tick(self):
        found = self.problems(TITLE, filled().replace(READ_LINE, READ_LINE[6:]))
        self.assertEqual(len(found), 1, found)
        self.assertIn('tick "I read every line of the diff"', found[0])


class WhoIsNotChecked(Checked):
    def test_a_bot_s_pull_request_passes_whatever_it_says(self):
        result = self.check("Bump astral-sh/setup-uv from 6.8.0 to 10.4.2", "Bumps it.", "Bot", False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Not checked", result.stdout)

    def test_a_draft_passes_until_it_is_ready(self):
        self.assertEqual(self.check("wip", "", "User", True).returncode, 0)
        self.assertEqual(self.check("wip", "", "User", False).returncode, 1)


class TheReport(Checked):
    def test_problems_are_numbered_and_followed_by_where_the_rules_are(self):
        result = self.check("wip", TEMPLATE, "User", False)
        numbered = [line for line in result.stdout.splitlines() if re.match(r"\d+\. ", line)]
        self.assertEqual([line.split(".")[0] for line in numbered], [str(n) for n in range(1, len(numbered) + 1)])
        self.assertIn("CONTRIBUTING.md", result.stdout.splitlines()[-1])

    def test_a_good_pull_request_says_so(self):
        result = self.check(TITLE, filled(), "User", False)
        self.assertIn("follow the template", result.stdout)
        self.assertNotIn("CONTRIBUTING.md", result.stdout)


if __name__ == "__main__":
    unittest.main()
