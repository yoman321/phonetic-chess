# Handoff

_Updated 2026-12-25 (homeserver-qwen)._

> **Shelved: `claude-haiku`.** The plan to move the AI to Claude Haiku 5.5 (branch `claude-haiku`, plan `plans/claude-haiku.md`) is shelved. The user chose to run on homeserver with the shared Qwen first (2026-12-25). Leave the branch alone. Haiku waits for the user to bring it back.

## Where things stand

The app moves off the cloud box onto homeserver, and the AI moves to the shared Qwen. Feature `homeserver-qwen`, branch `homeserver-qwen`, plan `plans/homeserver-qwen.md` (frozen, risk high, 4 grading rounds; round 4 was build amendment B1).

What changed:
- `compose.yaml` (apps stack for `deploy-app`): `db` on `/data/clients/phonetic-chess/pg` with backup labels, one-shot `migrate` (applies `schema.sql` with `psql -1` on every `up`), `backend` on the external `llm` network calling `http://llm:8080/v1`, `frontend` on `127.0.0.1:8090`. Limits on every service. DB password from `.env`.
- `compose.dev.yaml`: dev run on `127.0.0.1:8091`, named volume, LLM at `http://10.0.2.2:8080/v1`, `networks: !reset {}`.
- `backend/controller_operations/llm.py`: `LLM_BASE_URL`, `LLM_API_KEY` (placeholder `not-needed`), default model `qwen4-35b-a3b`, `LLM_REASONING_EFFORT` default `off`, `extra_body` only `reasoning_effort` (llama.cpp answers 500 to `reasoning_format`).
- Removed: CI `deploy` job, `scripts/deploy.sh`, `scripts/ci-deploy.sh`, `docker-compose.yml`, `docker-compose.prod.yml`, their tests, `test_groq_key_file.py`.
- Docs: README (dev run, deployment, admin steps), `docs/project.md` (commands, Verify on homeserver, ports, invariants), `docs/architecture.md`, `docs/gotchas.md`, `.env.example`, `frontend/index.html` and `og-image.svg` (retired host removed).

Privacy: the repo is public. Local branches `homeserver-qwen-draft-local` and `homeserver-qwen-draft-local2` hold early plan commits that named the admin account. Never push them; the user may delete them. `backend/tests/test_public_repo.py` checks the admin name and SSH alias only when `PRIVACY_EXTRA_NEEDLES` is set (homeserver runs); CI does not check that part.

Verify on homeserver runs in Docker (no venv, no node on the host): `docs/project.md`, Verify.

## For the user (agents cannot do these)

After the PR is merged, as the admin account with sudo: README → Deployment → One-time setup, steps 1-7. Step 7 is the first-deploy checklist: the `llm` network, the `/data/clients` folder and `http://llm:8080/v1` are first used there (a dev run swaps all three). The deploy-watch health URL checks nginx only.

AWS shutdown is yours: the EC2 instance, its EBS volume and Elastic IP, the Parameter Store parameter, the OIDC role and provider, and the GitHub repository variables `DEPLOY_ENABLED`, `AWS_ROLE_ARN`, `AWS_REGION`, `EC2_INSTANCE_ID`, `DEPLOY_DIR`. Game data on the EC2 database is not moved.

## Backlog (BACKLOG.md is gitignored, so listed here too)

- A backend health route that checks the database, for a deeper deploy-watch check.
- `frontend/public/og-image.png` still shows the retired host; re-render from the SVG or delete it.
- Old `plans/` files and `.claude/` agent settings still name the previous provider.
- Rate limiting and open CORS; other containers on the shared `llm` network can reach `backend:5001`.

## Next step

Build review round 1 is done and its fixes are in (`plans/homeserver-qwen.impl-review.md`, all lows fixed; the one medium is C1/C2 below). Verify passes after the fixes. A round 2 review is not needed for lows only.

C3 (privacy grep of the diff: only IPs 127.0.0.1, 10.0.2.2, 0.0.0.0, 172.17.0.2; 0 private-network names or key-like hits) and C4 (openai 1.109.1 `_client.py:132-137`, `_base_client.py:487-491,1862,397-400`; psycopg 3.3.3 `_cursor_base.py:459` sends a no-param execute as one simple query) are done.

Not done yet: C1 (compose config check as dev) and C2 (dev run with a live Qwen AI move). Both need a scratch root env file with `DB_PASSWORD`; the session's permission rules blocked writing and reading it on 2026-12-25, so they wait for the user's OK. No PR before C2 passes.
