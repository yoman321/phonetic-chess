# Gotchas

Known issues, symptom → fix. Delete an entry once its cause is fixed.

- `npm install --save-dev @testing-library/react` leaves
  `Cannot find module '@testing-library/dom'` → `frontend/.npmrc` sets
  `legacy-peer-deps=true`, so peers are not auto-installed. Install
  `@testing-library/dom` explicitly.
- `scripts/testdb.sh up` fails with `failed to connect to the docker API` →
  Docker Desktop is not running. The script falls back to a local `initdb`
  cluster, which needs postgres 16 on `PATH` (`brew install postgresql@16`).
- Editing `backend/.env` changes nothing until the backend is restarted →
  `load_dotenv()` runs once at import and the reloader watches only `.py` files.
  The compose stack's `.env` is the same: Docker reads it only at container
  start, so recreate the backend after editing it.
- A fast-tier test monkeypatches `pick_move_with_llm`, the move succeeds, and no
  `llm_calls` row is written → the fake ignores the `log=` keyword, so the
  `CallLog` has no attempts and `_persist_call_log` correctly declines to write
  an empty record. Intended: most fakes should ignore it. A test that means to
  reach the write must fill the log — `log.add_attempt(...)` and `log.finish(...)`
  — or it silently asserts nothing.

- `testdb.sh up` fails with `address already in use` on 55432 → something else
  holds the port; run `export "$(TESTDB_PORT=auto backend/scripts/testdb.sh up)"`
  to let Docker pick one.

- The move-prompt benchmark runs all 60 paid provider calls and only then dies
  with `this Build session requires the Codex CLI` → `judge.py` hardcodes Codex
  flags and `cli_info` checks the CLI name last, after the arms. Run it with
  `JUDGE_CLI=codex`, or judge the recorded `invocations.jsonl` by hand — the run
  directory under `backend/.benchmark-results/` keeps everything needed.

Removed 2026-09-09, cause fixed by Phase 4 of `plans/live-game-integrity.md`
(one connection per operation): rows left behind by an operation still holding a
row lock, three-or-more concurrent operations wedging in `Transaction.__exit__`,
and the `statement timeout` warning in integration teardown. The full suite now
runs in under a second with no warnings.

These come from Claude Code's sandbox on macOS (from the agent kit).

- In a Claude session, `git checkout` or `git stash` fails with "unable to unlink 'AGENTS.md': Operation not permitted" → the sandbox keeps `AGENTS.md` read-only. Run that git command in your own terminal.
- In a Claude session, `gh` fails with "x509: OSStatus -26276" → the sandbox blocks the macOS certificate check for Go tools. Run `gh` outside the sandbox.
- In a Claude session, `git push -u` prints "could not lock config file .git/config: Operation not permitted" → the sandbox blocks `.git/config`; the push itself worked. Ignore it, or set the upstream in your own terminal.
- In a Claude session, a shell command that writes under `.claude/skills/` or `.claude/agents/` fails with "Operation not permitted" → the sandbox blocks those folders for shell commands. Use the Edit or Write tool, which works there.
- In a Claude session, a command is denied that should be allowed → it contains text that `.claude/settings.json` denies (a deny pattern matches anywhere in the command, even inside a quoted string). Reword the command.
- A skill typed as `/name` does nothing, or opens something else → its name is a built-in command (`/status` is one). Rename the skill folder and its `name:` line; never reuse a built-in command name.
- In a Claude session, `backend/scripts/testdb.sh up` fails with "could not create shared memory segment: Operation not permitted" → the sandbox blocks Postgres's shared memory. Run `testdb.sh up`, the backend tests and `testdb.sh down` outside the sandbox.
- `testdb.sh up` fails with "postmaster became multithreaded during startup" in `$TMPDIR/pc-test-db/server.log` → the shell has no locale. Run it with `LC_ALL=en_US.UTF-8`.
- A stacked pull request is merged, but `main` does not have its work → it merged into the branch it was stacked on, not `main`. After the lower pull request merges, retarget the next one to `main` before merging it, or open new pull requests into `main`.
- A file written in `$TMPDIR` in a sandboxed command is missing, or stale, in an unsandboxed one (`gh`, `git push`) → the two have different `$TMPDIR`s (`/tmp/claude-501` vs `/var/folders/...`). Pass files to unsandboxed commands by an absolute path in the session scratchpad.
- New commits are pushed, but the pull request still shows an older head → it was merged while the work went on, and a merged pull request never takes new commits. Check `gh pr view <n> --json state` before pushing more to its branch; if merged, open a new pull request.
- On homeserver, `python3 -m venv` fails ("ensurepip is not available") and `npm` is not found → the host has no `python3-venv` and no Node, and dev has no sudo. Run Verify in Docker with CI's images (`docs/project.md`, Verify).
- A dev run fails with `network llm-phonetic-chess declared as external, but could not be found` → it was started with `compose.yaml` alone. Dev's Docker has no such network: always add `-f compose.dev.yaml`, which drops it.
- A dev run's `up` or `down` fails with `set LLM_API_KEY in .env` → `compose.yaml` checks `${LLM_API_KEY:?}` on every compose command. Add dev's own key (from the admin account) to the repo-root `.env`.
- A plan-grader agent says it wrote its review file, but the file is missing → the agent has Edit but no Write tool. Create the file with a placeholder line first, and tell it to Edit that line.
- After `docker compose ... up -d --force-recreate backend`, the frontend keeps its old start time → naming one service skips its dependents, so `depends_on: restart: true` never fires. A deploy runs a whole-project `up -d`, which does restart the frontend when the backend is recreated (seen in the dev run, 2026-12-25). To test it, rebuild the backend image and run a plain `up -d`.
