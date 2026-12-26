# Handoff

_Updated 2026-12-25 (revert-homeserver-qwen)._

> **Shelved: `claude-haiku`.** The plan to move the AI to Claude Haiku 5.5 (branch `claude-haiku`, plan `plans/claude-haiku.md`) is shelved. Leave the branch alone. Haiku waits for the user to bring it back.

## Where things stand

PR #11 (`homeserver-qwen`, merge commit `cb1f634`) is reverted, at the user's request on 2026-12-25. The user's words: "actually stop the phonetic chess plan for running everyting on the server, the only thing I want to allow is that the llm api hits the home server instead of groq, the rest will continue to run on aws", then "restore first, and then I will tell you how to connect to the llm".

Feature `revert-homeserver-qwen`, branch `revert-homeserver-qwen`, plan `plans/revert-homeserver-qwen.md` (frozen). One commit, `git revert -m 1 cb1f634`. The tree now equals `a4205a1` (main just before #11), except this file and the plan.

- AWS stays production. The EC2 box runs 0c83b62 with Groq and works.
- Back again: the CI `deploy` job, `scripts/deploy.sh`, `scripts/ci-deploy.sh`, `docker-compose.yml`, `docker-compose.prod.yml`, the Groq client and key-file code in `backend/controller_operations/llm.py`, their tests, and the pre-#11 docs and invariants.
- Gone again: `compose.yaml`, `compose.dev.yaml`, the Qwen settings in `llm.py`, and the post-#11 tests, including `test_public_repo.py` (the privacy check). `plans/homeserver-qwen.md` is in git history at `cb1f634`.
- Merging this PR re-enables the CI `deploy` job to EC2 when the repository variable `DEPLOY_ENABLED` is `true`. The first such deploy also brings PR #10 (`key-change-restart`, merged at `a4205a1` but never deployed): `scripts/deploy.sh` compares the key with the old key file on tmpfs and recreates `backend` and `frontend` if the file is missing (after a reboot) or the key changed (plan `plans/key-change-restart.md`, check C1).

Verify on homeserver (no venv or Node on the host) runs in Docker. The restored `docs/project.md` does not list those commands. They were the `python:3.12-slim` and `node:20-alpine` runs from `cb1f634`'s `docs/project.md`, Verify.

## For the user (agents cannot do these)

If you made these on homeserver for #11, undo them as the admin account:

- The stack folder `/home/apps/stacks/phonetic-chess` (and any running stack from it, with its data under `/data/clients/phonetic-chess/`).
- Any `deploy-watch` `projects.conf` line for phonetic-chess. With `compose.yaml` gone from `main`, `deploy-app` would fail on it.

Do not shut down AWS: the instance, Parameter Store key, OIDC role and the `DEPLOY_ENABLED`, `AWS_ROLE_ARN`, `AWS_REGION`, `EC2_INSTANCE_ID`, `DEPLOY_DIR` variables are all needed again.

## Backlog (BACKLOG.md is gitignored, so listed here too)

- Bring back a privacy check for the public repo (`test_public_repo.py` left with the revert).
- Old `plans/` files and `.claude/` agent settings still name the previous provider.
- Rate limiting and open CORS.

## Next step

The user reviews and merges this PR. Then the next feature: point the AI's LLM calls at homeserver's Qwen instead of Groq, while the rest stays on AWS. The user will say how the EC2 box reaches the LLM. Do not start it before they do: it touches network reach and a key (Stop and ask in `AGENTS.md`).
