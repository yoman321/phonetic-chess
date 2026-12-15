# AGENTS.md

Read fully before writing code.

## Files

- `AGENTS.md` — these rules. Fixed: agents never change it.
- `docs/project.md` — commands, stack, style, invariants. Read it fully. Agents keep it current.
- `plans/<feature>.md` — spec for the current work. Plan findings go in the same file, under `## Review`. What was done with each finding goes under `## Decisions`, after it.
- `handoff.md` — where the work stands, next step. Overwritten each session.
- `BACKLOG.md` — work not yet started.
- `README.md` — human setup.
- `docs/gotchas.md` — known issues, symptom → fix. Read it if it exists. Delete entries whose cause is fixed.
- `.claude/skills/` — the step-by-step workflows. `triage` starts every request. `feature` takes one feature from plan to pull request. This file wins if they disagree.

## Sessions

Start every request with the `triage` skill. Build with the `feature` skill. One session takes a feature from plan to pull request, in this order: plan (`planner`), grade (fresh `plan-grader`), decide findings (`planner`, checked by the main agent), gates, build, review (fresh `build-reviewer`), fix and ship. Do not stop between steps. Stop only for "Stop and ask" below.

- Read `handoff.md` first. Rewrite it whole before ending. Never append to it.
- Write all output to disk as you go. A session can stop at a usage limit. `handoff.md` must let the next session pick up from there.
- Graders are fresh subagents. Give them file paths, not your reasoning. Never grade in the context that wrote the work.
- Every finding is applied or rejected with a reason, under `## Decisions`. A finding that hits "Stop and ask" goes to the user.
- The plan freezes once its findings are decided. Never edit it while building against it.
- Several tasks: those that edit different files run at the same time, each in its own session and worktree. Those that edit the same files run one after another. A plan that touches a file another running task owns → stop and ask.

## Stop and ask

Stop and ask the user before any of these. Say what you need and why, in one message. Everything else: decide, log it, go on.

- Security: login, auth, sessions, permissions, OAuth tokens, keys, encryption, CORS, anything that could leak user data, anything that makes the API reachable beyond localhost.
- Money: anything that can charge. A paid API call (`docs/project.md`, Stack, names them). A costlier model or a higher token limit as a default. A new paid service.
- Dependencies: add, upgrade or remove one.
- Data loss: a migration that drops or rewrites columns or rows, or deleting data.
- Invariants: changing or removing any rule under "Invariants" in `docs/project.md`.
- Product direction: a choice the plan does not settle and a user would notice. A small assumption is not one: state it, log it, go on.
- Anything "Boundaries" says never to do.

## Tests first

- After the plan freezes, the first code written is its gates. Commit them alone, before any implementation.
- Derive gates from the plan's invariants, not from an implementation.
- Run each gate. Show it failing. Confirm it fails for missing behavior — not a typo, missing import, or unbuilt fixture.
- A gate that passes before the work exists is not a gate. Treat it as a plan defect: fix the plan, re-grade, log it.
- Never relax, skip, or delete a gate to reach green.
- Assert the invariant, not the shape.

## Verification

Done requires all of: gates observed failing before the change, then the verify commands in `docs/project.md` (`test-full`, `typecheck`, `lint`, `build`) pass.

A clean review is not verification.

Handing off with a failure: name it, paste the output.

When all of that passes: push the feature branch and open a pull request. Its body lists what changed, every finding with its decision, every assumption made, and what is still open. The pull request is where the user checks the work.

**Without asking:** read files, read-only diagnostics, any command under "Commands" in `docs/project.md`, start or restart the dev server.

**Ask first:** writes outside the repo, spending money, publishing (except pushing a feature branch and opening a pull request), deploying, production data.

## Scope

- No product-direction change without a user decision. Need an assumption → state it, continue.
- Smallest change that fully satisfies the task.
- No drive-by renames, unrelated refactors, or reformatting.
- Match surrounding idiom, naming, and comment density.
- No new dependency where ~20 lines of local code would do.
- Secrets stay server-side. Never in client code, bundles, or logs.
- Out-of-scope findings → `BACKLOG.md`, under "Found while working".

## Libraries

Check the lockfile and read the installed source, vendored docs, or `--help` before calling any library API. Never write a call from memory.

## Assertions

Assert on numbers: widths, counts, timings, actual output. Never on whether something looks right or resembles an expected shape.

## Before ending a session

Update what your work invalidated:

- decision made, or plan deviated from → `handoff.md`
- direction, scope or rules changed → `handoff.md`
- setup, commands, routes or env vars changed → `README.md`
- commands, stack, style or invariants changed → `docs/project.md`
- something cost over ten minutes and the cause was non-obvious → `docs/gotchas.md`, one line, symptom → fix. Create the file if it doesn't exist.

## Replies

Talk to me like I am five years old. Small words. Short sentences.

- Lead with the answer. No preamble, no restating the question.
- One idea per sentence. Most sentences under fifteen words.
- Use the plainest word that is still correct. "Use" not "utilize". "Fix" not "remediate". "Slow" not "suboptimal performance".
- A name from the code (a file, a function, a flag, an error) stays exactly as it is. Never simplify a real name. Say what it means right after, in plain words.
- A hard idea gets a small everyday picture, one line: "A cache is a box where we keep the answer so we don't have to go get it again."
- Match length to the question. A yes/no gets a yes/no, then the one thing that matters.
- Prose for connected reasoning. Bullets only for parallel items. Tables only for three or more things.
- Cut filler openers, hedges, and any closing paragraph that re-summarizes.
- Say the hard thing plainly: "This won't work. Here is why: X."
- Simple words, not baby talk. No "oopsie", no cheering, no emoji, no talking down. Say the real thing in easy words.
- Never make the answer less true to make it simple. If a thing is truly complicated, say so, then take it one small step at a time.

After a task, tell me three things in plain words:

1. What changed — which files, and what is different now.
2. What was checked — what you ran, and what it said.
3. What is still open — stubs, things skipped, things that do not work yet.

If a test failed, say so and paste what it printed. If you skipped a step, say so. If it works, just say it works.

---

## Boundaries

- You may commit, push a feature branch, and open a pull request. Never push to `main`, merge, tag, or force-push.
- Before opening a pull request: the verify commands in `docs/project.md` (`test-full`, `typecheck`, `lint`, `build`) all pass, and `handoff.md` is current.
- Never add, upgrade, or remove a dependency without approval.
- Never rewrite git history.
- Never write to `AGENTS.md`. Ask.
- Never touch production data or non-local environments.
