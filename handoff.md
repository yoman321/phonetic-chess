# Handoff

_Updated 2026-12-16 (ci-cd)._

> **Separate reminder: on or after 2026-12-23**, build the `claude-haiku` plan (move the AI from Groq to Claude Haiku 5.5). It lives on branch `claude-haiku`, plan `plans/claude-haiku.md` (frozen, approved), with its own `handoff.md`. Ask the user before starting. Nothing in `ci-cd` touches it.

## Current work

Feature `ci-cd` on branch `ci-cd`, cut from `origin/main` at ea8e7e6. Plan `plans/ci-cd.md`, frozen, with one graded build-time amendment.

Asked 2026-12-16: "I need to build a ci/cd pipeline to auto update and build docker on my remote session using aws ec2 instance right now, what do you recommend". Offered three ways to reach the box; the user chose "SSM + OIDC". Answers to the plan's open questions: add the three GitHub-owned actions pinned by SHA ("Yes, add them"); every push to `main` may deploy ("Every push to main"); public deploy logs are fine. The user also said: "deploy is needed, but not deplying ec2 itself, we just need the docker to rebuild right?" Yes: a deploy only rebuilds Docker on the existing box.

What was built:
- `.github/workflows/ci.yml`: job `test` (PRs and pushes to `main`) runs the Verify commands plus `backend/scripts/check_skips.py`; job `deploy` (push to `main`, after `test`, only when repo variable `DEPLOY_ENABLED` is `true`) runs `scripts/ci-deploy.sh`.
- `scripts/ci-deploy.sh` (runner): validates inputs, gets the GitHub OIDC token into a 0600 file, lets the AWS CLI assume `AWS_ROLE_ARN`, sends one SSM `AWS-RunShellScript` (lock, fetch, `merge --ff-only <sha>`, `sh scripts/deploy.sh <sha>`), polls up to 180 x 10 s.
- `scripts/deploy.sh` (box): HEAD check, `compose build`, db up `--no-recreate`, `schema.sql`, `compose up -d`, health check `404` on `/api/sessions/deploy-healthcheck`.
- Gates G1-G4 in `backend/tests/` (`test_ci_workflow.py`, `test_deploy_script.py`, `test_ci_deploy_script.py`, `test_check_skips.py`, helper `stub_bin.py`). 71 tests, all seen failing first for the missing files (commit 7716400).
- Docs: README "Automatic deploys (CI/CD)" with the one-time AWS and GitHub setup; `docs/project.md` Commands, Databases → Production, Stack, Paid calls, one new invariant; `BACKLOG.md` (local) out-of-scope items.

Deviation: G1's `${{` name pattern was `[A-Z_]+`, which rejected the plan's own `EC2_INSTANCE_ID`. Widened to `[A-Z0-9_]+`, logged as amendment 8, graded by a fresh `plan-grader` (0 high, 0 medium).

Checked in docs/source before coding: OIDC token field `value` (actions/toolkit `oidc-utils.ts`), AWS CLI env vars, `send-command` / `get-command-invocation` flags and status values, action SHAs (checkout v7.0.1, setup-python v7.1.0, setup-node v7.2.0) and their inputs.

## Where it stands

Verify passed locally: backend 433 passed, 11 skips (all live-provider; `check_skips.py` says "433 ran, 11 allowed skips"); frontend 20 passed; lint exit 0; build exit 0. Typecheck and backend lint do not exist. Docker Desktop was not running; the test database was an already-running local `initdb` cluster on 55432 (a sandboxed `testdb.sh up` cannot start one: shared memory is blocked).

Not testable here: the workflow on GitHub and the real AWS path. The PR's own `test` run is the first real check of the workflow. The deploy path is untested until the user does the README setup and sets `DEPLOY_ENABLED`.

## Next step

Build review (`build-reviewer`), then push `ci-cd` and open the pull request. After merge, the user does README → "One-time setup".
