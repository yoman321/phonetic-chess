# Handoff

_Updated 2026-12-16 (param-store-secrets)._

> **Separate reminder: on or after 2026-12-23**, build the `claude-haiku` plan (move the AI from Groq to Claude Haiku 5.5). It lives on branch `claude-haiku`, plan `plans/claude-haiku.md` (frozen, approved), with its own `handoff.md`. Ask the user before starting. Nothing here touches it.

## Where things stand

- `ci-cd` (PR #7) and `ci-free-port` (PR #8) are merged into `main`. Deploys work: run 49924636707 went green on 2026-12-16.
- The user's open step: turn off root SSH (`PermitRootLogin no`) after checking an `ec2-user` login and a Session Manager session work.

## Current work

Feature `param-store-secrets` on branch `param-store-secrets`, cut from `origin/main` at 0caf690. Plan `plans/param-store-secrets.md`, frozen; 6 grader findings decided (5 applied, 1 applied another way).

Asked 2026-12-16: "I want also to move the secrets to github (ci/cd) pipeline, so it's nost just plain text in the ec2 box". Told that the key would land in SSM's command history if GitHub sent it, the user chose "ok then use the recommend aws secret store" (Parameter Store). That approved the security change and the rewrite of the `docs/project.md` invariant that began "CI and deploy hold no secrets". Told `AmazonSSMManagedInstanceCore` already lets the box read every parameter, the user said "Yes, go on" (accept it).

What changed:
- `scripts/deploy.sh`: checks `AWS_REGION`; new step 2 after the `HEAD` check: `/run` must be tmpfs, then `aws ssm get-parameter --with-decryption` straight into a 0600 file in `/run/phonetic-chess` (dir 0700), atomic `mv`; prints only the AWS error code on failure; exports `GROQ_SECRET_FILE` and `COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml`.
- `docker-compose.prod.yml` (new): backend gets `GROQ_API_KEY_FILE=/run/secrets/groq_api_key` and a `file:` secret from `${GROQ_SECRET_FILE:?}`.
- `backend/controller_operations/llm.py`: `_read_groq_key()`; file wins when `GROQ_API_KEY_FILE` is set; missing or empty file raises at import.
- `scripts/ci-deploy.sh`: last SSM line is `AWS_REGION='<region>' sh scripts/deploy.sh <sha>`.
- Tests: `test_deploy_script.py` (G1), `test_ci_deploy_script.py` (G2), new `test_groq_key_file.py` (G3, G4, R1, R2). 15 gate tests seen failing first (commit cdf2b48).
- Docs: README (Environment Variables; deploy steps; new "Groq key in Parameter Store" with the user's 6 steps, reboot and key-change notes), `docs/architecture.md` Configuration, `docs/project.md` (invariant rewritten, Infra, Paid calls). BACKLOG (local) has 5 new items.

Checked: C1 in a scratch copy with a dummy `.env`: `docker compose -f docker-compose.yml -f docker-compose.prod.yml config -q` exits 0 with `GROQ_SECRET_FILE` set and 1 with it unset; the merged config gives only `backend` the secret. Verify: backend 474 passed, 11 allowed skips, check_skips rc 0; frontend test, lint, build rc 0. Typecheck and backend lint do not exist.

The user must do README "Groq key in Parameter Store" steps 1-4 **before** merging; until then every deploy stops at the key read and leaves the old stack serving.

Build review: 0 findings (`plans/param-store-secrets.impl-review.md`).

## Next step

The PR is open. The user does README "Groq key in Parameter Store" steps 1-4, then merges; then steps 5-6 on the box. Watch that first deploy's log for `deploy: reading GROQ_API_KEY from Parameter Store` and a green health check.
