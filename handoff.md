# Handoff

_Updated 2026-12-17 (key-change-restart)._

> **Separate reminder: on or after 2026-12-23**, build the `claude-haiku` plan (move the AI from Groq to Claude Haiku 5.5). It lives on branch `claude-haiku`, plan `plans/claude-haiku.md` (frozen, approved), with its own `handoff.md`. Ask the user before starting. Nothing here touches it.

## Where things stand

- `ci-cd` (PR #7), `ci-free-port` (PR #8) and `param-store-secrets` (PR #9) are merged into `main`. The box runs 0c83b62.
- The Groq key now comes from Parameter Store. Live check 2026-12-17 03:52 UTC (user approved test games on production): an AI move was played by Groq and explained (game `vs2tzhq1`). Earlier tries hit `401 Invalid API Key` (bad paste in Parameter Store), then a stale key file (deploy not re-run, backend not recreated). Test games `vslzqjq0`, `fk6rh5dm`, `21s2ullf`, `t2eplpyb`, `vs2tzhq1` were left idle on production.
- The user's open steps: README "Groq key in Parameter Store" step 6 (delete the `GROQ_API_KEY=` line from the box's `backend/.env`, re-run the deploy); turn off root SSH.

## Current work

Feature `key-change-restart` on branch `key-change-restart`, cut from `origin/main` at 0c83b62. Plan `plans/key-change-restart.md`, frozen; 5 grader findings decided (3 applied, 2 applied another way).

Asked 2026-12-17: offered "make the deploy restart the backend whenever the key changes"; the user said "Yes, build it".

What changed:
- `scripts/deploy.sh`: after the key read, `cmp -s` against the old key file; new bytes or no old file create an empty `recreate-pending` marker in `/run/phonetic-chess`. After `docker compose up -d`, if the marker exists: `docker compose up -d --no-deps --force-recreate backend frontend` (frontend because nginx resolves `backend` once at start), then remove the marker. A failed run keeps it, so the next deploy still recreates.
- Tests: `backend/tests/test_deploy_script.py` G1-G5, R1-R2; happy-path order and `STEPS` moved to the new spec. 7 gate tests seen failing first (commit 1fb431e).
- Docs: README (Environment Variables, deploy steps 2 and 6, "To change the key"), `docs/architecture.md` Configuration, `docs/project.md` CI note, `docs/gotchas.md` (key edit not taking effect), BACKLOG (local; key-rotation item removed, IP question added).

Checked: Verify: backend 482 passed, 11 allowed skips, check_skips rc 0; frontend test, lint, build rc 0. Typecheck and backend lint do not exist.

Build review: 0 findings (`plans/key-change-restart.impl-review.md`).

## Next step

The PR is open; the user merges it. After merge: C1 in the plan (backend start time unchanged on a same-key deploy, changed on a new-key deploy; note the backend IP).
