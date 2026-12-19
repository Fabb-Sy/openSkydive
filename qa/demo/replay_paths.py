"""Skip only a complete, nonempty pull request diff containing documentation alone."""
import json
import os
import subprocess
from pathlib import Path


def docs_only(paths, expected):
    return bool(paths) and len(paths) == expected and all(
        path.endswith((b".md", b".rst")) for path in paths
    )


def skip():
    if os.getenv("GITHUB_EVENT_NAME") != "pull_request":
        return False
    try:
        pr = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["pull_request"]
        revision = pr["base"]["sha"] + "..." + pr["head"]["sha"]
        files = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", revision, "--"])
        return docs_only(files.rstrip(b"\0").split(b"\0"), pr["changed_files"])
    except (OSError, KeyError, TypeError, ValueError, subprocess.CalledProcessError):
        return False


if __name__ == "__main__":
    print("skip=" + str(skip()).lower())
