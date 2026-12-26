---
name: feature
description: Use to build or change behavior in this repo (code, schema, the docs that go with it), from plan to pull request. Runs the AGENTS.md session: plan, grade, decide, gates, build, verify, review, ship. Runs in its own session that triage starts, never in the main chat. Not for read-only questions (use investigate).
---

# Feature: plan to pull request

`AGENTS.md` holds the rules. This file is the checklist, with the commands that work here. Read `AGENTS.md`, `docs/project.md`, `handoff.md` and `docs/gotchas.md` first.

Pick a short kebab-case name, `<feature>`. Commit after every step.

## 0. Where this runs

This skill runs in its own session (or, where there are no sessions, a subagent), started by `triage` at effort `high` in its own worktree. It never runs in the main chat: the main chat brainstorms and hands off. If you find yourself in the main chat with a feature to build, hand it to `triage` step 4 instead.

**Run on your own.** The user wants to do as little as possible. Never stop to ask about a finding, a fix or a re-run: decide it, log it under `## Decisions`, go on. Stop only for an item on the "Stop and ask" list in `AGENTS.md` (security, money, dependencies, data loss, Invariants, product direction). When one comes up, ask it, keep working on everything it does not block, and pick it up when the user answers.

**Talking to a finished agent** (the cross-checks in steps 3 and 9). Each Agent result gives the agent's `agentId`. Write every grader's and reviewer's `agentId` and lens in `handoff.md` as you launch it. Load SendMessage once (ToolSearch `select:SendMessage`) and send to the `agentId`, never the agent's type name: three agents share one type. An id lost (the session stopped and restarted): launch a fresh agent with the same lens, pointed at its own file, to do that cross-check.

Steps go in order: each needs the one before. Inside a step, agents with no work in common run at the same time: send their Agent calls in one message, and wait for all of them before the next step.

**Risk.** After step 2, and again after each step 4, read the plan and set its risk on the status line: `_Status: draft <date>. Risk: high._` or `Risk: normal`. High: the plan touches a rule under "Invariants", auth, sessions, tokens or keys, anything that can charge, a migration that changes or drops data, or more than 5 files to edit. High risk gets three graders and three reviewers with verifiers. Normal gets one of each. Every grading, in any step, uses the plan's current risk.

## 1. Branch

```bash
git fetch origin
git checkout --no-track -b <feature> origin/main
```

Branch from `origin/main`, not local `main`: local `main` can be behind GitHub. `--no-track` keeps git from writing `.git/config`, which the sandbox blocks. In a worktree the session was given, branch there.

## 2. Plan — `plans/<feature>.md`

Launch the `planner` agent. Give it the user's words, the feature name and the code paths to read. Read its plan yourself before grading. It must have these sections, in order:

- `_Status: draft <date>._` and who asked, with their words in quotes.
- `## Goal`: numbered problems, each with why it matters. Then `**Done when**`.
- `## Design`: one subsection per goal. Name files and functions. Say why for each choice.
- `## Invariants this keeps`: each invariant from `docs/project.md` the work comes near.
- `## Gates`: G1, G2, ... Each says the file, unit or database, and the exact numbers it asserts.
- `## Assumptions`: A1, A2, ...
- `## Out of scope`: what goes to `BACKLOG.md`.
- No `## Review round` heading: the grader adds it (the `planner` agent's instructions).

The plan names real files and functions. Never a library call from memory: the installed source is checked.

**Overlap check.** If this task was started by `triage` next to other tasks, compare the files the plan will edit with the files your brief says you must not touch. If your plan touches a file another running task owns, stop and tell the user before building. Name the file and the other task. Do not grade, gate or build until they answer.

## 3. Grade

Give each grader the plan path and the code paths to read. Not your reasoning.

Each round of grading has its own number, `<n>`, starting at 1. Tell every grader its round.

- **Risk normal:** one `plan-grader`, all checks. It writes the plan's `## Review round <n>`.
- **Risk high:** three `plan-grader` agents at the same time, one per lens: `invariants`, `gates`, `scope`. Each writes only `plans/<feature>.review-<lens>.md`, never the plan.
  - **Cross-check.** When all three are done, send each grader a message (SendMessage, so it keeps its context), all three at once: "Cross-check: read the other two review files, then update only your own." Each grader adds what the others made it see, marks a finding of another lens it thinks is wrong as `DISPUTE <lens> #<n>: why`, and marks one that repeats its own as `SAME AS <lens> #<n>`. No grader edits another's file.
  - **Merge.** When all three cross-checks are done, write the plan's `## Review round <n>` yourself, at the end of the plan: one `### <lens>` part per file, findings copied as written, duplicates kept once, each dispute kept next to the finding it disputes. Then delete the three files.

## 4. Decide

Launch the `planner` agent again to decide round `<n>`'s findings, under `## Decisions round <n>`, right after `## Review round <n>`. Check its decisions. One line per finding: **Applied**, **Applied another way**, or **Rejected**, with the reason. Check the grader's claims against the code before you accept them. A finding that hits "Stop and ask" goes to the user. 

**Re-grade loop.** Rounds 2 and 3 are part of deciding the findings, so the plan is not frozen yet (`AGENTS.md`: it freezes only when every finding is decided, from every grading round). If any high or medium finding was applied, grade again: step 3 with fresh graders at the current risk, round `<n+1>`, on the changed parts only, pointed at the earlier rounds' sections so they check each fix landed. Earlier rounds stay in the plan as written. Then step 4 again. Stop when a round finds nothing high or medium, or after 3 rounds. Findings still open after round 3 go under `## Open questions` and in the pull request body. A Stop-and-ask item under `## Open questions` blocks the freeze: ask the user and wait for that answer. When nothing blocks, set the status to **frozen**. After this, the plan changes only to fix a defect found while building (steps 5 and 6).

## 5. Gates

- Write the tests. If they need new names to compile, add compile-only stubs that do nothing, each commented "stub for the <feature> gates".
- Run them. Each must fail because the behavior is missing, not because of a typo or a fixture. A gate that passes now is a plan defect (`AGENTS.md`): fix the plan, have fresh graders at the plan's risk grade the change in a new round, log it, then rewrite the gate.
- Existing tests that assert the old behavior move to the new spec in this same commit. Never relax one.
- Commit the gates alone.

## 6. Build

Write the code. Commit each chunk.

**Split build.** If the plan's work falls into parts that edit no file in common, you may give each part to a `general-purpose` agent at effort `high`, all at the same time. Each brief: its part of the plan, the files it owns, the files it must not touch, "do not commit, do not touch test files from the gates commit". When all are done, read each part's diff, then commit each part on its own. Parts that share a file: build them yourself, one after another.

Same failure after 3 fix attempts → stop: open a draft pull request that names the failure, pastes the output and says what was tried. If the plan turns out wrong: stop, fix the plan, have fresh graders at the plan's risk grade the change in a new round, log it under that round's `## Decisions round <n>`, then go on.

## 7. Verify

Run the verify commands in `docs/project.md` (Commands → Verify): `test-full`, `typecheck`, `lint`, `build`. Each must exit 0.

Check that the tests that need a database or other service ran, not skipped. `docs/project.md` says how.

## 8. Docs

Update what the work changed, as `AGENTS.md` → Sessions lists it, plus `BACKLOG.md` (drop what is fixed, add what you found) and `.env.example` if there is one. Rewrite `handoff.md` whole.

## 9. Review

Each round of review has its own number, `<n>`, starting at 1. Give each reviewer the plan path, `base: origin/main` (to find the gates commit), `since` (round 1: `origin/main`; later rounds: the last commit the round before reviewed) and its output path.

Output paths: round 1 alone writes `plans/<feature>.impl-review.md`; later rounds alone write `plans/<feature>.impl-review.r<n>.md`. With lenses, each writes `plans/<feature>.impl-review-<lens>.md`, merged into the round's path, then deleted. Give each verifier its file, the plan path, `base`, `since` and the other two lens files' paths.

- **Risk normal:** one `build-reviewer`, all checks, to the round's path.
- **Risk high:** three `build-reviewer` agents at the same time, one per lens: `security`, `gates-plan`, `rules`. Each writes `plans/<feature>.impl-review-<lens>.md`.
  - **Cross-check.** When all three are done, send each reviewer a message (SendMessage), all three at once: "Cross-check: read the other two review files, then update only your own." Same marks as in step 3: added findings, `DISPUTE <lens> #<n>: why`, `SAME AS <lens> #<n>`.
  - **Verify.** When all three cross-checks are done, launch three `verifier` agents at the same time, one per file. Each verifier also reads the disputes the other files raise against its file's findings.
  - **Merge.** When all three verifiers are done, write the round's path: the **CONFIRMED** findings, under `### <lens>`, duplicates kept once, and one line counting the **REJECTED** ones. Delete the three lens files.

Decide each finding under `## Decisions` in the round's file: **Fixed** (with the commit), or **Rejected** (with the reason and the evidence). Fix every finding you do not reject (at high risk, only CONFIRMED ones reach you). Only one that hits "Stop and ask" goes to the user.

**Fix loop.** After the fixes, run steps 7 and 8, then review again: step 9 with fresh reviewers at the current risk, round `<n+1>`, `since` the last commit round `<n>` reviewed, pointed at round `<n>`'s file so they check each fix landed. Stop when a round confirms nothing high or medium, or after 3 rounds. Findings still open after round 3 go in the pull request body, under "still open".

## 10. Ship

```bash
git push -u origin <feature>
```

"could not lock config file .git/config" after a push is the sandbox. The push worked. Run `gh pr create --base main --head <feature> --title "..." --body-file <file>` outside the sandbox (`docs/gotchas.md`).

PR body: what changed; risk level; checks, with one failing line per gate from step 5; every finding with its decision (plan and build review); assumptions; auto-merge on or off, and why; still open. End with the attribution line.

**Auto-merge.** Turn it on only when all of these hold. Any doubt means off.

- `docs/project.md` has a `## Auto-merge` section. No section: off.
- The pull request is not a draft, and step 7 passed on its last commit.
- Neither the diff (`git diff --name-only origin/main...<feature>`, then the diff itself) nor the plan touches anything in that section's list, its paths included.
- No "Stop and ask" item came up in this session.
- No high or medium finding is left under "still open".

Then, outside the sandbox:

```bash
gh pr merge <number> --auto --squash
```

GitHub merges once the branch's required checks pass. With none required, it may merge right away. If it says auto-merge is not allowed for the repo, do not change the repo's settings: name the fix in step 11 (`gh repo edit --enable-auto-merge`, for the user to run). Off: say which line of the list it hit, in the PR body and in step 11.

## 11. Tell the user

Three things, in plain words: what changed, what was checked, what is still open. Say whether auto-merge is on, and if not, why. This report goes back to the main chat.
