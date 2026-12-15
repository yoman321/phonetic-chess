---
name: project-status
description: Use when the user asks where the project stands, what is left to do, what blocks the next step (for example the front end), or what to work on next. Reads handoff, backlog, plans, git and open pull requests, and answers in order of what blocks. Changes nothing. (Not named "status": Claude Code has a built-in /status.)
---

# Project status: where things stand, what is next

Read only. No edits, no commits.

## Read

1. `handoff.md`: current work, "Needs the user", "Open work".
2. `BACKLOG.md`: both lists, including "Found while working".
3. `plans/*.md`: the first line of each. Any plan not **frozen**, or frozen with no merged PR, is open work.
4. Git: `git fetch origin` then `git log --oneline origin/main -10`, and `git branch -a --no-merged origin/main`.
5. Open pull requests: `gh pr list` (outside the sandbox: `docs/gotchas.md`).
6. If the question is about a goal (say, "ready for the front end?"): read the code that goal needs. For an API, list the routes (`docs/project.md`, Commands → Routes, says how). Check each thing the goal needs against the code, not against the docs.

## Answer

Group items, most urgent first:

- **Blocks the goal**: with why, in one line each.
- **Good to fix**: real problems that do not block.
- **Can wait**.
- **Already fine**: what the user might worry about but need not.
- **Needs the user**: from `handoff.md`, still not done.

Name each item by its real name (a route, a file, a setting). End with your pick of what to do first, and ask whether to start it with the `feature` skill.
