# Handoff

_Updated 2026-12-16 (ci-free-port)._

> **Separate reminder: on or after 2026-12-23**, build the `claude-haiku` plan (move the AI from Groq to Claude Haiku 5.5). It lives on branch `claude-haiku`, plan `plans/claude-haiku.md` (frozen, approved), with its own `handoff.md`. Ask the user before starting. Nothing here touches it.

## Where things stand

- `ci-cd` (PR #7) is merged into `main`. The user did the one-time AWS and GitHub setup. The first deploy, run 49924636707, went green on attempt 4 on 2026-12-16; https://phoneticchess.duckdns.org answered 200 and the API 404 for a missing game. On the way: attempt 1 hit a port clash on GitHub's runner (55432 in use); attempt 2 hit `AssumeRoleWithWebIdentity` denied (the user fixed the trust policy); attempt 3 hit `compose build requires buildx 0.17.0 or later` (the user installed buildx v0.39.1 on the box).
- The box now runs `main` at 2e0074a. It had been on b864d44.
- The user's open step: turn off root SSH (`PermitRootLogin no`), and optionally close port 22 once Session Manager works.

## Current work

Feature `ci-free-port` on branch `ci-free-port`, cut from `origin/main` at 2e0074a. Plan `plans/ci-free-port.md`, frozen, one graded build-time amendment (7: the zero-count workflow check became regression check R5, since it passed before the work).

Asked 2026-12-16: the user said "Yes, make it" to a PR that lets CI pick a free port for the throwaway test database, plus doc notes. Also asked "so on ec2, let the ci pick any unused port?": no, only GitHub's runner; EC2 is untouched.

What changed:
- `backend/scripts/testdb.sh`: `TESTDB_PORT=auto` runs the container with `-p 127.0.0.1::5432` (Docker picks the port), retries `docker run` up to 3 times, reads it back with `docker port`, validates `127.0.0.1:<1-65535>`, and prints one `TEST_DATABASE_URL=...` line. Unset: unchanged, 55432. Other values exit 2. Auto mode without Docker exits 1.
- `.github/workflows/ci.yml`: `TESTDB_PORT=auto backend/scripts/testdb.sh up >> "$GITHUB_ENV"`.
- Tests: `backend/tests/test_testdb_script.py` (G1, R1-R4), `test_ci_workflow.py` (G2, R5). 15 gate tests seen failing first (commit 3faabd1).
- Docs: `docs/gotchas.md` (trust policy, buildx, busy 55432), README (Tests; One-time setup step 2: buildx 0.17+ with checksum-checked install), `docs/architecture.md`, `docs/project.md` Databases.

Checked before coding: `-p 127.0.0.1::5432` in Docker's parser source (empty host port is allocated by the daemon); `docker port` prints `host_ip:host_port`; `$GITHUB_ENV` takes `NAME=value` and later steps see it. The PR's own CI run is the live check.

## Next step

Verify, build review, push, open the PR, and confirm its CI run shows `testdb.sh: test database on 127.0.0.1:<port>` and the backend tests pass.
