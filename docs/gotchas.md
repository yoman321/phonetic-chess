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
  A stale value (for example an old `LLM_BASE_URL` or `LLM_MODEL`) reaches the
  browser as an error: a phrase is rejected, or the AI plays only engine moves.
  Restart the backend after every edit.
- A fast-tier test monkeypatches `pick_move_with_llm`, the move succeeds, and no
  `llm_calls` row is written → the fake ignores the `log=` keyword, so the
  `CallLog` has no attempts and `_persist_call_log` correctly declines to write
  an empty record. Intended: most fakes should ignore it. A test that means to
  reach the write must fill the log — `log.add_attempt(...)` and `log.finish(...)`
  — or it silently asserts nothing.

- The `deploy` job fails with `Not authorized to perform sts:AssumeRoleWithWebIdentity` →
  the deploy role's trust policy must match: provider ARN with the account id,
  `aud` `sts.amazonaws.com`, `sub` `repo:yoman321/phonetic-chess:ref:refs/heads/main`
  (README, One-time setup, step 4).
- The `deploy` job fails at build with `compose build requires buildx 0.17.0 or later`
  → install a newer buildx plugin on the box (README, One-time setup, step 2).
- `testdb.sh up` fails with `address already in use` on 55432 → something else
  holds the port; run `export "$(TESTDB_PORT=auto backend/scripts/testdb.sh up)"`
  to let Docker pick one.
- On homeserver, `docker compose up` fails to bind `127.0.0.1:8080` → the shared
  LLM owns that port, and the invariant fixes the frontend on it. Run the backend
  from a shell (`LLM_BASE_URL` unset), or run the tests with the Docker commands
  in `docs/project.md`, Verify.
- On EC2 the host reaches `https://<homeserver MagicDNS name>/v1`, but the
  backend container gets "name not found" and every AI move is an engine move →
  Docker's DNS forwards container lookups to the upstream resolvers and skips
  the host's tailnet resolver. The admin sets `dns` in `/etc/docker/daemon.json`
  (Tailscale's DNS resolver first, then the VPC resolver) and restarts Docker
  (README, "The LLM over Tailscale", step 4). Never put the IP in `LLM_BASE_URL`:
  the certificate names only the MagicDNS name, so TLS would fail.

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
