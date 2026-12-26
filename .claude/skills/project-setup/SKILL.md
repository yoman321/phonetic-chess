---
name: project-setup
description: Use when the user asks to set up a repo with the agent kit - a new project, or an existing repo that has no AGENTS.md or docs/project.md yet, or types /project-setup. Copies the kit's starter files, reads the code to fill in docs/project.md, asks only what the code cannot tell, runs the verify commands once, and commits. Not for changing behavior (use feature).
---

# Project setup: a repo from the agent kit

The kit's source of truth is the GitHub repo `https://github.com/yoman321/agent-kit`, branch `main`. Copy the starter files from a fresh clone of it, never from a folder on this computer. `~/Desktop/agent-kit` is only this computer's working copy: the shared skills and agents reach every repo through links from it in `~/.claude/skills/` and `~/.claude/agents/`, so they are never copied. This skill copies only what each repo owns.

## Rules

- Never overwrite a file the repo already has. List what was there before you start, and leave it as it was.
- Never read, print or create `.env`, keys or tokens.
- Never guess a command. Read it from the `Makefile`, `package.json` scripts, `pyproject.toml`, `Cargo.toml`, `go.mod` or the README, or check it with `--help`. A command you cannot find stays a blank and goes on the questions list.
- Installing from an existing lockfile is fine. Adding, upgrading or removing a dependency is not: ask.
- Never run a test against a database that may hold real data. If you cannot tell which database is the test one, do not run the tests that need it.
- Do not push, and do not open a pull request unless the user asks.
- In a Claude session the sandbox may block shell writes to `AGENTS.md` and under `.claude/`. If a copy fails with "Operation not permitted", write that file with the Write tool from the clone's copy. Writing `.claude/settings.json` may ask the user to approve: that is expected.
- The clone needs the network to reach `github.com`. If the sandbox blocks it, run the clone again outside the sandbox. If it fails for any other reason (offline, repo gone), stop and say so. Never fall back to `~/Desktop/agent-kit` without asking.

## Steps

1. **Check the start.**
   - Clone the kit into a fresh temp folder. Use the path it prints wherever this skill says `$KIT`.

     ```bash
     KIT="$(mktemp -d)/agent-kit" && git clone -q --depth 1 https://github.com/yoman321/agent-kit.git "$KIT" && echo "$KIT" && git -C "$KIT" rev-parse --short HEAD
     ```

     Note the commit it prints: step 8 records it.
   - If `~/Desktop/agent-kit` exists, check it matches GitHub: `git -C ~/Desktop/agent-kit fetch -q && git -C ~/Desktop/agent-kit status -sb`. The shared skills and agents run from it. If it is behind `origin/main` or has changes not pushed, do not touch it: say so in the answer, with the fix (`git -C ~/Desktop/agent-kit pull`, or commit and push its changes).
   - The folder is a git repo. If not, run `git init`.
   - `~/.claude/CLAUDE.md` loads the kit's `personal.md` (`grep -q 'agent-kit/personal.md' ~/.claude/CLAUDE.md`). If not, do not change it: name in the answer the line from `KIT.md` → Once per computer that adds it.
   - Note what exists already: `AGENTS.md`, `CLAUDE.md`, `docs/project.md`, `handoff.md`, `BACKLOG.md`, `.gitignore`, `.claude/settings.json`, and any old agent files (an `AGENTS_template.md`, `.cursorrules`, a `.github/copilot-instructions.md`). Old ones you leave alone, but name them in the answer.
   - If `docs/project.md` exists without the template's marker comment (`grep -q 'Fill in every <...> below' docs/project.md` fails), the repo is already set up. Check only that it has the headings the shared skills read: `### Verify`, `### Databases`, `### Routes` (or a line saying there is no API), a `Paid calls` line, `## Invariants`, `## Auto-merge`, `## Agents and skills`. A repo with no `## Auto-merge` never auto-merges: offer to add the section from `$KIT/docs/project.md`. Name any that are missing, and say its length in words (`wc -w`): over about 2000, offer to move detail to `docs/architecture.md` as in step 4. Offer to add what is missing, and stop. Do not judge by `<...>` text: real commands hold placeholders like `--user <id>`.
   - If the marker is there, the setup is unfinished: go on, and fill only what is still blank.

2. **Copy the starter files.**

   ```bash
   rsync -a --ignore-existing --exclude .git --exclude KIT.md --exclude CLAUDE.md --exclude personal.md --exclude README.md --exclude .claude/skills --exclude .claude/agents --exclude .claude/worktrees --exclude .claude/settings.local.json --exclude '.claude/.cc-*' "$KIT/" ./
   ```

   This brings `AGENTS.md`, `docs/project.md`, `docs/architecture.md`, `docs/gotchas.md`, `handoff.md`, `BACKLOG.md`, `plans/.gitkeep`, `.gitignore` and `.claude/settings.json`, each only if missing.

   - If the repo already had a `.gitignore`, add each line of `$KIT/.gitignore` that it lacks, at the end, under `# agent kit`.
   - If `~/.claude/CLAUDE.md` already loads the kit's `AGENTS.md` (`grep -q 'agent-kit/AGENTS.md' ~/.claude/CLAUDE.md`), delete the `AGENTS.md` you just copied (only if it was not there in step 1): the rules would load twice.

3. **Write `CLAUDE.md`.**
   - If it is missing: `@AGENTS.md` and `@docs/project.md`, one per line. Leave out `@AGENTS.md` if step 2 removed it.
   - If it exists: add the same import lines at the top, and keep everything else. Facts in it that belong in `docs/project.md` move there in step 4; say which.

4. **Fill in `docs/project.md` from the code.** Read before writing. The template's lines are the least to fill: add any other command or fact the repo needs.

   **Keep it short.** Every session loads it whole, so keep it under about 2000 words. It holds what any task needs: commands, the stack in one or two lines a part, style, invariants. Detail only some tasks need goes in `docs/architecture.md`, one section per part: how a service, worker or screen behaves, its settings, exact versions, library quirks. Never put a rule there: a rule a session must always follow stays in `docs/project.md`. Never put there what the code says plainly.
   - **Stack:** language and version, where the code lives, dependencies (names only) and the lockfile, from the package files. Exact versions and how each part works go in `docs/architecture.md`.
   - **Commands:** every one you find (setup, test-fast, test-full, test-single, typecheck, lint, build, run, db-up, migrate, and the like), from the `Makefile`, scripts or README. One test-single line per test runner that has one. Write a command as it must really be typed, with the arguments it needs.
   - **Verify:** the four commands a pull request must pass. Then, for each test runner (Go, pytest, node, ...), how to see its database tests ran and were not skipped: the skip message to look for, or the skip count that must be 0.
   - **Databases:** names from the config, `docker-compose*.yml` or `.env.example` (never `.env`). If the config names no separate test database, or points the test setting at the same database as the app, do not invent a name: leave the test database blank, say so in the Databases section, and ask in step 6.
   - **Routes:** a grep that lists the API routes. Check it against the code: a helper that registers routes for you (a `mount(...)`, a router group) needs its own line. Delete the section if there is no API.
   - **Paid calls:** any SDK, command or setting that bills (an LLM API, a cloud service), and what turns it on. If none: "None."
   - **Style:** the test framework and where tests sit, then 3 to 8 rules for patterns you see repeated, the ones a new contributor would get wrong. One short real snippet where a pattern is unclear.
   - **Invariants:** draft the ones the code and README show plainly (all times in UTC, a table that is append-only, a server bound to localhost, data that is never logged). Mark each drafted one `(from the code; confirm)`. They are confirmed or cut in step 6.
   - **Auto-merge:** keep the template's list. Fill the paths line with the folders that hold payments, billing, infra, deploy or auth code, from the tree. Mark it `(from the code; confirm)`, or write "none" if there are none.
   - **Agents and skills:** keep the template's paragraph. List any skill in this repo's own `.claude/skills/`, and say what it does in one line. If one has the name of a shared skill (`ls ~/.claude/skills`), say so in the answer: the shared one wins.
   Fill each template blank with what you found. Keep the headings: the shared skills read them by name.

5. **Settings.** In `.claude/settings.json`, add the hosts the package manager needs to `sandbox.network.allowedDomains`: Go `proxy.golang.org`, `sum.golang.org`; Python `pypi.org`, `files.pythonhosted.org`; npm `registry.npmjs.org`; Rust `crates.io`, `static.crates.io`. Add a `Bash(...)` deny rule only for a command that costs money by itself. A cost that a setting turns on (an environment variable, a config value) cannot be blocked by a deny rule: write it in Paid calls and say so in the answer.

6. **Ask once.** One message with every question the code could not answer. Always include:
   - Which database is the test one, and which, if any, holds real data.
   - What costs money, if step 4 found nothing sure.
   - The drafted invariants: keep, change or cut each, and any rule to add (data that must never be logged, deleted or sent out).
   - The auto-merge list and its paths: what else must never merge without them.
   In an empty repo, also ask the stack. Put each answer in `docs/project.md`, and drop `(from the code; confirm)` from the ones confirmed. Blanks the user skips stay blank, listed in `handoff.md`. When no blank is left, delete the `<!-- Fill in every <...> below ... -->` comment.

7. **Run the verify commands once.**
   - Install from the lockfile first if needed. Read a setup target before running it: if it creates `.env` or anything else beyond packages, run only its install commands.
   - Run the tests that need a database only against the test database confirmed in step 6. Without one, skip them and say so.
   - Note each exit code, and the skip counts from step 4. A failure is not yours to fix here: record it, with the lines that show why.

8. **`handoff.md`.** Rewrite it whole: today's date, "set up from the agent kit at <commit from step 1>", each verify command with its result (pass or fail), what is still blank, the next step.

9. **Commit.** On a repo with no commits: commit on the current branch. Otherwise: `git checkout -b project-setup`, then commit. Add each file this skill wrote or changed by name (`plans/.gitkeep`, not `plans/`), then check `git status` shows nothing of yours left out.

## Answer

Three things, in plain words:

1. What changed: the kit commit the files came from; each file copied, written or edited; what was already there and left alone; old agent files found.
2. What was checked: each verify command, its exit code and skip count.
3. What is still open: whether `~/Desktop/agent-kit` is out of step with GitHub, blanks left in `docs/project.md`, its length in words, invariants not yet confirmed, costs a deny rule cannot block, failures, and whether to push the branch and open a pull request.
