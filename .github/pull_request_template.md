<!-- Title: [Fix], [Feat], [Docs], [CI] or [Chore], then what changes for the user.
     Example: [Fix] Grey out the mic and say so when voice is not available -->

## Why

<!-- The problem this solves, and who has it. What happens today, on main, that should not?
     "Fixes #N" if it closes an issue, "Refs #N" if it is part of one. -->

## What changes

<!-- One example of the behaviour before and after. -->

## Not in this PR

<!-- Anything left out on purpose, and why it can wait. "Nothing" if it is complete. -->

## How I checked it

<!-- The commands you ran and what they printed. For a fix: the test that fails without it.
     For anything you can see: a before and after picture or clip. -->

- Tried on: <!-- e.g. macOS 15, Windows 11, Ubuntu 24.04 (X11) -->
- Not checked: <!-- e.g. Windows, a real model. A check you did not run is fine if it is listed here. -->

## Does it change what the agent can see, do or send?

<!-- "No", or what changes: a permission, a network destination, data stored on disk, a dependency,
     or when the agent asks first, pauses or stops. -->

- [ ] `scripts/test.sh` passes on my machine.
- [ ] The five live demos pass on the reviewed head (code changes only; see CONTRIBUTING.md). Run by: <!-- who, which system, which commit, the summary lines; or "docs/qa/CI only" -->
- [ ] I read every line of the diff, including lines an AI tool wrote. AI tools used: <!-- none, or which and for what -->
