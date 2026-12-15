---
name: feature
description: Use to build or change behavior in this repo (code, schema, the docs that go with it), from plan to pull request. Runs the AGENTS.md session: plan, grade, decide, gates, build, verify, review, ship. Not for read-only questions (use investigate).
---

# Feature: plan to pull request

`AGENTS.md` holds the rules. This file is the checklist, with the commands that work here. Read `AGENTS.md`, `docs/project.md`, `handoff.md` and `docs/gotchas.md` first.

Pick a short kebab-case name, `<feature>`. Commit after every step.

## 1. Branch

```bash
git checkout -b <feature> main
```

## 2. Plan — `plans/<feature>.md`

Launch the `planner` agent (`docs/project.md`, Models). Give it the user's words, the feature name and the code paths to read. Read its plan yourself before grading. It must have these sections, in order:

- `_Status: draft <date>._` and who asked, with their words in quotes.
- `## Goal`: numbered problems, each with why it matters. Then `**Done when**`.
- `## Design`: one subsection per goal. Name files and functions. Say why for each choice.
- `## Invariants this keeps`: each invariant from `docs/project.md` the work comes near.
- `## Gates`: G1, G2, ... Each says the file, unit or database, and the exact numbers it asserts.
- `## Assumptions`: A1, A2, ...
- `## Out of scope`: what goes to `BACKLOG.md`.
- No `## Review` heading: the grader adds it (`.claude/agents/planner.md`).

The plan names real files and functions. Never a library call from memory: the installed source is checked.

**Overlap check.** If this task was started by `triage` next to other tasks, compare the files the plan will edit with the files your brief says you must not touch. If your plan touches a file another running task owns, stop and tell the user before building. Name the file and the other task. Do not grade, gate or build until they answer.

## 3. Grade

Launch the `plan-grader` agent. Give it the plan path and the code paths to read. Not your reasoning.

## 4. Decide

Launch the `planner` agent again to decide the findings. Check its decisions. Under `## Decisions`, one line per finding: **Applied**, **Applied another way**, or **Rejected**, with the reason. Check the grader's claims against the code before you accept them. A finding that hits "Stop and ask" goes to the user. Set the status to **frozen**. The plan does not change after this.

## 5. Gates

- Write the tests. If they need new names to compile, add compile-only stubs that do nothing, each commented "stub for the <feature> gates".
- Run them. Each must fail because the behavior is missing, not because of a typo or a fixture.
- Existing tests that assert the old behavior move to the new spec in this same commit. Never relax one.
- Commit the gates alone.

## 6. Build

Write the code. Commit each chunk. Same failure after 3 fix attempts → stop: open a draft pull request that names the failure, pastes the output and says what was tried. If the plan turns out wrong: stop, fix the plan, have a fresh `plan-grader` grade the change, log it under `## Decisions`, then go on.

## 7. Verify

Run the verify commands in `docs/project.md` (Commands → Verify): `test-full`, `typecheck`, `lint`, `build`. Each must exit 0.

Check that the tests that need a database or other service ran, not skipped. `docs/project.md` says how.

## 8. Docs

Update what the work changed: `README.md` (routes, settings), `.env.example` if there is one, `docs/project.md` (commands, stack, style), `BACKLOG.md` (drop what is fixed, add what you found), `docs/gotchas.md` (anything that cost over ten minutes). Rewrite `handoff.md` whole.

## 9. Review

Launch the `build-reviewer` agent with the plan path and `git diff main...<feature>`. Decide each finding under `## Decisions` in `plans/<feature>.impl-review.md`. Fix, then run step 7 again.

## 10. Ship

```bash
git push -u origin <feature>
```

"could not lock config file .git/config" after a push is the sandbox. The push worked. Then `gh pr create --base main --head <feature> --title "..." --body-file <file>`. If `gh` fails in the sandbox, run it outside (`docs/gotchas.md`).

PR body: what changed; checks, with one failing line per gate from step 5; every finding with its decision (plan and build review); assumptions; still open. End with the attribution line.

## 11. Tell the user

Three things, in plain words: what changed, what was checked, what is still open.
