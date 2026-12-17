"""Checks the title and description in a pull request event file against .github/pull_request_template.md."""

import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

TEMPLATE = Path(__file__).resolve().parents[1] / ".github" / "pull_request_template.md"
TITLE = re.compile(r"\[(Fix|Feat|Docs|CI|Chore)\] \S.*")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# ponytail: a "## " line inside a pasted code block ends its section early; skip fenced blocks if that misfires.
HEADING = re.compile(r"^## +(.+?)[ \t]*$", re.MULTILINE)
BOX = re.compile(r"^- \[([ xX])\] (.*)$", re.MULTILINE)
READ_DIFF = "I read every line of the diff"
AI_TOOLS = re.compile(r"AI tools used:[ \t]*\S")


class PullRequest(NamedTuple):
    title: str
    body: str
    by_bot: bool
    draft: bool


def read_event(path: Path) -> PullRequest:
    pull = json.loads(path.read_text(encoding="utf-8"))["pull_request"]
    return PullRequest(
        title=pull["title"],
        body=(pull["body"] or "").replace("\r\n", "\n"),
        by_bot=pull["user"]["type"] == "Bot",
        draft=pull["draft"],
    )


def sections(markdown: str) -> dict[str, str]:
    """Each `## ` heading with the words under it; comments and checklist lines are not words."""
    parts = HEADING.split(BOX.sub("", COMMENT.sub("", markdown)))
    return {heading: " ".join(text.split()) for heading, text in zip(parts[1::2], parts[2::2])}


def title_problems(title: str) -> list[str]:
    if TITLE.fullmatch(title):
        return []
    return ["Title: start with [Fix], [Feat], [Docs], [CI] or [Chore], then say what changes for the user."]


def section_problems(body: str, template: str) -> list[str]:
    written, wanted = sections(body), sections(template)
    missing = [f'Section "{heading}" is missing. Keep every heading of the template.'
               for heading in wanted if heading not in written]
    unfilled = [f'Section "{heading}" is not filled in.'
                for heading, untouched in wanted.items() if written.get(heading) in ("", untouched)]
    return missing + unfilled


def checklist_problems(body: str) -> list[str]:
    plain = COMMENT.sub("", body)
    boxes = BOX.findall(plain)
    found: list[str] = []
    if not any(READ_DIFF in text and mark != " " for mark, text in boxes):
        found.append('Checklist: tick "I read every line of the diff".')
    if not AI_TOOLS.search(plain):
        found.append('Checklist: after "AI tools used:" write "none", or the tool and what it did.')
    return found


def problems(pull: PullRequest, template: str) -> list[str]:
    return title_problems(pull.title) + section_problems(pull.body, template) + checklist_problems(pull.body)


def main(argv: list[str]) -> int:
    pull = read_event(Path(argv[1]))
    if pull.by_bot or pull.draft:
        print("Not checked: this pull request is a draft, or a bot opened it.")
        return 0
    found = problems(pull, TEMPLATE.read_text(encoding="utf-8"))
    if not found:
        print("The title and the description follow the template.")
        return 0
    # The pull request's own words are never printed: GitHub reads a log line that starts with :: as a command.
    for number, problem in enumerate(found, 1):
        print(f"{number}. {problem}")
    print('Edit the title or the description and this check runs again. The rules are under "Pull requests" in CONTRIBUTING.md.')
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
