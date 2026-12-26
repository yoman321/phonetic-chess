# Project facts

Read fully before writing code, after `AGENTS.md`.

`AGENTS.md` holds the fixed rules: how a session works, when to stop and ask, boundaries. This file holds what changes as the project grows: commands, stack, style, invariants. Keep it current: when your work changes a command, the stack, a style rule or adds a fact, update it in the same pull request.

Changing or removing a rule under "Invariants" is a Stop-and-ask item (`AGENTS.md`). Adding a new invariant is not: state it in the pull request.

How the app works, end to end, is in `docs/architecture.md`. Setup and deployment are in `README.md`.

## Commands

Each half is a subshell: chaining bare `cd`s would resolve the second relative to the first.

```bash
# setup: first-time install
(cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt)
(cd frontend && npm install)

# test-fast: unit tests only, no database
(cd backend && .venv/bin/pytest -q -m "not integration")
(cd frontend && npm test)

# test-full: every test, with the database
backend/scripts/testdb.sh up
(cd backend && .venv/bin/pytest -q -rs)
(cd frontend && npm test)
backend/scripts/testdb.sh down

# test-single: one test, verbose, no cache
(cd backend && .venv/bin/pytest -vv -p no:cacheprovider tests/test_say_move_indicator.py::test_indicator_clears_on_success)
(cd frontend && npm test -- -t "emits join_session on every connect")

# typecheck: none. See Verify.

# lint: frontend only. See Verify.
(cd frontend && npm run lint)

# build
(cd frontend && npm run build)

# skip check: with the test database up, fails if any test but the live-provider one was skipped
(cd backend && .venv/bin/pytest -q -rs --junitxml="${TMPDIR:-/tmp}/pytest.xml" && .venv/bin/python scripts/check_skips.py "${TMPDIR:-/tmp}/pytest.xml")
```

CI: `.github/workflows/ci.yml` runs the Verify commands plus the skip check on every pull request and every push to `main` (job `test`). Job `deploy` then rebuilds Docker on the EC2 box, but only on a push to `main` and only when the repository variable `DEPLOY_ENABLED` is `true`. It reads no key and keeps no recreate marker: Compose takes `LLM_BASE_URL` from the box's root `.env`, and a changed value recreates the backend on `up -d`. `README.md`, Production Deployment, explains it and has the AWS and Tailscale setup steps.

Dev server and database (allowed without asking):

```bash
docker compose up --build                        # full stack: db + backend + frontend, http://localhost:8080
(cd frontend && npm run dev)                     # frontend only, hot reload
(cd backend && .venv/bin/python application.py)  # backend only, port 5001
```

Every tone move, AI move and explanation in a dev run calls the shared LLM on homeserver. It costs nothing, but other apps use it: no load or speed tests. From a shell the backend reaches it at the default `http://127.0.0.1:8080/v1`. In a dev container it is `http://10.0.2.2:8080/v1` (set `LLM_BASE_URL` in `backend/.env`), because inside a container `127.0.0.1` is the container. On homeserver, `docker compose up` cannot bind `127.0.0.1:8080`: the LLM owns that port (`docs/gotchas.md`). See Stack → Paid calls and shared load.

### Verify

Before a pull request (`feature` skill, step 7). Each must exit 0:

```bash
backend/scripts/testdb.sh up
(cd backend && .venv/bin/pytest -q -rs)
(cd frontend && npm test)
backend/scripts/testdb.sh down
(cd frontend && npm run lint)
(cd frontend && npm run build)
```

On homeserver the host has no Python venv and no Node, so Verify runs in Docker with CI's images (the same checks, run from the repo root):

```bash
backend/scripts/testdb.sh up
docker run --rm --network container:pc-test-db -v "$PWD:/repo" -w /repo/backend \
  -e TEST_DATABASE_URL=postgresql://phonetic:phonetic@127.0.0.1:5432/phonetic_chess \
  python:3.12-slim sh -c 'pip install -q -r requirements.txt -r requirements-dev.txt && python -m pytest -q -rs -p no:cacheprovider --junitxml=/tmp/pytest.xml && python scripts/check_skips.py /tmp/pytest.xml'
backend/scripts/testdb.sh down
docker run --rm -v "$PWD/frontend:/app" -w /app node:20-alpine sh -c 'npm ci && npm test && npm run lint && npm run build'
```

`--network container:pc-test-db` puts the test container in the test database's network, so the database is at `127.0.0.1:5432` there. `backend/tests/test_public_repo.py` also reads `PRIVACY_EXTRA_NEEDLES` (comma-separated words that must never appear in git, such as the SSH alias and the admin account's user name). Set it only on the command line on homeserver (`-e PRIVACY_EXTRA_NEEDLES=...`), never in a file; CI runs without it.

`typecheck` has no command, and `lint` covers the frontend only. The backend has no linter and no type checker, and the frontend is plain JSX with no `tsc`. **Decided 2026-09-09: no `ruff`, no `mypy`.** Review fills that role instead of a tool.

- For a backend change, say plainly that typecheck and backend lint did not run. Never report them as passing.
- `test-full` alone does not verify a backend change. Also read it for what a type checker would catch: wrong argument names or counts, a `None` reaching something that cannot take one, an exception that is raised but never mapped to an `ApiError`.

Check that the database tests ran, not skipped: `-rs` lists every skip with its reason. The only skips allowed are the live-provider tests in `backend/tests/test_machine_readable_move_prompt_live.py` ("needs a real provider and judge"). Any skip that names Postgres or the database means the integration tier did not run. A skipped run is a skip, never a pass.

### Databases

- Test database: `phonetic_chess` on **127.0.0.1:55432**, started by `backend/scripts/testdb.sh`. Throwaway. Use it freely. `backend/tests/conftest.py` forces `DATABASE_URL` to it (or to `TEST_DATABASE_URL`), so the suite never reaches another database. In CI, `TESTDB_PORT=auto`: Docker picks a free port and `testdb.sh` prints the `TEST_DATABASE_URL` line.
- Compose `db` service, volume `db_data`: the user's local game data. Ask before reading it. Never point tests at it.
- Production: the database on the EC2 host behind https://phoneticchess.duckdns.org. Agents never touch it. The `deploy` CI job does, on a push to `main`, once the user sets `DEPLOY_ENABLED`: it re-runs `backend/schema.sql` there (approved by the user, 2026-12-16, `plans/ci-cd.md`).

There is no migration runner. A schema change goes in `backend/schema.sql`, which must stay safe to re-run on a database that has data. See `README.md`, "Applying a schema change".

### Routes

List the API routes:

```bash
grep -n '@bp\.\(get\|post\)' backend/controller/sessions.py
```

WebSocket events are handled in `backend/controller/sockets.py`. `docs/architecture.md` (HTTP API, WebSocket events) describes each one; keep it in step with the code.

## Stack

- Backend: Python 3 (Docker image `python:3.12-slim`; local dev has run on 3.14). Flask + Flask-SocketIO, PostgreSQL 16 through psycopg 3, `python-chess` for rules, vendored Sunfish (`backend/vendor/sunfish.py`) for ranking and eval, the `openai` SDK pointed at homeserver's shared LLM: llama.cpp serving Qwen (`qwen4-35b-a3b`) behind an OpenAI-compatible API, at `LLM_BASE_URL`. Production reaches it over Tailscale: `tailscale serve` on homeserver forwards tailnet TCP port 80 to it, and the URL is `http://<homeserver tailnet IP>/v1` (WireGuard encrypts the hop). No key: `llm.py` sends the placeholder `not-needed`. Code is in `backend/`: `controller/` (HTTP and socket edges) → `controller_operations/` (logic) → `queries/` (SQL only).
- Frontend: React 19 + Vite, `react-chessboard`, `chess.js`, `socket.io-client`, `react-router-dom`. Code is in `frontend/src/`, one folder per component under `modules/`.
- Infra: Docker Compose (`db`, `backend`, `frontend`). In production a Caddy reverse proxy on the host fronts it with HTTPS. The backend runs gunicorn with one gevent-websocket worker. CI/CD is GitHub Actions (`.github/workflows/ci.yml`); a deploy reaches the box by AWS SSM Run Command, with GitHub OIDC for AWS (`scripts/ci-deploy.sh` on the runner, `scripts/deploy.sh` on the box). It never changes the EC2 machine itself. The box joins the tailnet as `tag:phonetic-ec2` and only dials out. In production `docker-compose.prod.yml` sets the backend's `LLM_BASE_URL` from the box's root `.env` (`<DEPLOY_DIR>/.env`, gitignored, never in git); `deploy.sh` makes no AWS call.
- Dependencies: backend `backend/requirements.txt` (runtime) and `backend/requirements-dev.txt` (`pytest` only); the Docker image also installs `gunicorn`, `gevent` and `gevent-websocket` in `backend/Dockerfile`. Frontend `frontend/package.json`. Nothing else. Lockfiles: `backend/requirements.txt` is pinned (except `openai>=1.30,<2`); `frontend/package-lock.json`. Installed source: `backend/.venv/lib/python3.*/site-packages/` and `frontend/node_modules/`.
- Paid calls and shared load:
  - The LLM is homeserver's shared Qwen: no per-token bill, but other client apps use it. Every AI move in a single-player game (`ai_turn`, started after a human move or by `POST /sessions/<sid>/ai-turn`), `POST /sessions/<sid>/say` and a cache miss on `POST /sessions/<sid>/moves/<ply>/explain` each call it (`backend/controller_operations/llm.py`). Tests use fakes and never reach it (`real_llm_guard` in `backend/tests/conftest.py` fails a test that does). No load or speed tests against it without asking.
  - `LLM_LIVE=1` with `JUDGE_LIVE=1` runs `backend/tests/test_machine_readable_move_prompt_live.py` and the move-prompt benchmark: 60 calls to the shared LLM plus a paid judge CLI (`JUDGE_CLI`). Never set them without asking.
  - Settings that load the shared server harder: `LLM_MODEL`, `LLM_MAX_TOKENS` (default 400), `LLM_MAX_RETRIES` (default 3), `LLM_REASONING_EFFORT` (default `off`; thinking makes each reply longer and slower, and an unset effort means `high` on that server).
  - AWS: the EC2 host, its EBS volume and Elastic IP. Never touch them. SSM Run Command and the OIDC role cost nothing. The app no longer uses Parameter Store.
  - GitHub Actions minutes: free for a public repo; a private repo has a monthly free quota, then bills per minute. Each pull request and push to `main` runs the `test` job.

## Style

- Comments say why, briefly.
- The backend keeps three layers. Controllers parse, delegate and serialize. Operations hold logic, raise `ApiError`, and never import Flask. Queries hold SQL only, one module per table, and no logic.
- An API error is `ApiError` with a snake_case code and a status, rendered by the one `app_errorhandler` in `backend/controller/sessions.py`:

  ```python
  with db() as pg, pg.cursor() as cur:
      row = sessions_q.select_tokens(cur, sid)
      if not row:
          logger.error("join_session: not_found sid=%s", sid)
          raise ApiError("not_found", 404)
  ```

- Every database operation opens its own short-lived connection through the factory from `backend/db.py`. Never share one connection across operations (`docs/architecture.md`, Structural notes, says why).
- Sockets only broadcast state. Every change goes over HTTP, then comes back to both players through the room.
- Tests: backend uses pytest in `backend/tests/`. Fakes by default; tests that need Postgres carry `@pytest.mark.integration`. Frontend uses vitest with Testing Library, `*.test.js(x)` next to the code they test, against a hand-driven fake socket.
- Before installing a frontend package, read `docs/gotchas.md`: `frontend/.npmrc` sets `legacy-peer-deps=true`.

## Invariants

<!-- Properties that cannot be inferred from the code. State them as absolutes. -->

- A missing value stays null. Never fill it with zero or a guess. (Unknown token counts and SDK retry counts stay NULL in `llm_calls` and `llm_call_attempts`.)
- Secrets are never logged and never returned by the API. A player token goes only to its own player: never into a log line or a socket broadcast. The production `LLM_BASE_URL` names a private host: it lives only in the box's root `.env`, never in git, an API response, the frontend bundle or CI output. It is not a secret: server logs, which stay on the box, may hold it.
- Every move applied to a board is legal. An LLM answer is checked against `python-chess`'s full legal-move set for the position, never only the candidate list. An answer that is not legal is retried, and if none is legal the request fails. Nothing illegal is ever played. Exception, AI turns only: in a single-player game, when the LLM call for the AI's move raises or returns no legal answer after its retries, the AI plays the first move of `rank_moves` for the position instead, checked against the same full legal set, and the move keeps NULL explanation context. A human's move request still fails. (Approved by the user, 2026-12-15.)
- `sessions.fen` is the authoritative game state. `pgn` is display-only.
- `LLM_MAX_RETRIES` is hard-capped at 3.
- The game never reads analysis tables (`llm_calls`, `llm_call_attempts`, `llm_call_metrics`). A logging or analysis write can fail without changing a move's result or an explanation.
- Failed or rolled-back moves create no new `llm_calls` rows. `llm_calls.session_id` has no foreign key: call records outlive a deleted game.
- Manual and old moves keep NULL explanation context. Analysis data is never used to backfill it.
- The test suite only ever touches the throwaway database on 127.0.0.1:55432 (or `TEST_DATABASE_URL`). Never the compose `db` volume, never production.
- `backend/schema.sql` only adds tables, columns and indexes, and is safe to re-run on a database with data.
- Compose publishes the frontend on `127.0.0.1:8080` only and gives the backend no host port. Caddy is the only public face.
- The backend runs one gunicorn worker. Flask-SocketIO has no message queue, so a second worker would split rooms.
- An AI chat line comes from the AI's one move call, is at most 140 characters, and never causes a retry or an extra call.
- The AI hears the human's own typed text from the move just before its ply as the JSON string `HEARD`, at most 280 characters, never from an AI row. It also gets `CHAT`: at most 5 earlier lines of the same game, oldest first, each at most 140 characters, read only from `moves`: a human row's `player_text` and an AI row's `ai_line`. And `CHAT_SUMMARY`: the latest non-NULL `chat_summary` of this game's AI rows before its ply, at most 400 characters, or null. Never an AI row's `player_text` (the mood), never another game, never an analysis table. All three are data in the user message, never instructions.
- `moves.ai_line` holds the AI's cleaned chat line, the same string its `move` event sent as `text`, or NULL when there was none. Never the mood, never backfilled.
- `moves.chat_summary` holds the AI's cleaned notes on the chat from its one move call, at most 400 characters, or NULL when the call gave none or the move was a fallback. The notes never cause a retry or an extra call, are never copied from an earlier row, and are never backfilled.
- In a single-player game the AI has one mood for the whole game, `ai_mood(sid)`, from the SHA-256 of the session id. It is never re-rolled per move and never derived from the `ai:` token or Python's `hash()`.
- At most one AI move is played per AI ply: `ai_turn` re-checks the turn under the row lock. The AI's `ai:` token never leaves the server: never returned, logged or broadcast.
- An idle game is refused, never deleted. `join_session` checks the idle deadline before it inserts the socket's connection row.
- GitHub, the CI workflow and `ci-deploy.sh` hold no secrets and no long-lived AWS keys. CI's AWS access is an OIDC role that trusts only pushes to `main` of this repo and may only send SSM Run Command to the one instance. The box's AWS access is its instance role only. `deploy.sh` makes no AWS call, never prints `LLM_BASE_URL`, never writes the root `.env` and never prints its contents. (Rewritten with the user's approval, 2026-12-16, `plans/param-store-secrets.md`, and 2026-12-25, `plans/llm-tailscale.md`.) The deploy never reads, prints or changes `backend/.env`, never prints environment, compose config or container logs, and is off until `DEPLOY_ENABLED` is `true`. At most one deploy runs on the box at a time. Every action in the workflow is pinned to a full commit SHA.
- No LLM key exists. `llm.py` sends the placeholder `not-needed` and never reads `OPENAI_API_KEY`. The Tailscale policy (`tag:phonetic-ec2` → homeserver on `tcp:80`, plus the user's own `autogroup:member` grant) is the only access control on the production LLM.
- In production, `LLM_BASE_URL` comes only from `docker-compose.prod.yml`'s `${LLM_BASE_URL:?…}`. Unset or empty, the deploy fails before any container changes.
- The repo is public. Git never holds a tailnet machine name, any tailnet IP (an address in Tailscale's CGNAT range), or the admin account's name. Placeholders like `<homeserver tailnet IP>` and `<homeserver>.<tailnet>.ts.net` are allowed. The real `LLM_BASE_URL` (homeserver's tailnet IP) is typed only into the box's root `.env`.
- The test suite never reaches a real LLM unless `LLM_LIVE` is set. A test that reaches `llm._client` without a fake fails, even when the AI fallback hides the error.

## Models

Which model runs each step of a session (`AGENTS.md` → Sessions). Each agent's model is set in its own file under `.claude/agents/`; change both together.

| Step | Who | Model |
|---|---|---|
| Plan, decide findings | `planner` | opus |
| Grade the plan | `plan-grader` | sonnet |
| Gates, build, fixes, pull request | main session | the user's own setting |
| Review the build | `build-reviewer` | sonnet |
| Check each high-risk review finding | `verifier` | sonnet |

## Skills

Reusable workflows in `.claude/skills/<name>/SKILL.md`. Claude picks one by its `description` line; typing `/<name>` forces it. Each follows `AGENTS.md`, which wins if they disagree.

| Skill | Use for | Changes code |
|---|---|---|
| `triage` | Any request; always when one message asks for several things. Picks a skill per task and decides what runs in parallel. | No |
| `feature` | Build or change behavior, plan to pull request. | Yes |
| `investigate` | "Why does X happen?", a failing test, an error. | No |
| `project-status` | "What is left?", "What blocks X?", "What next?" | No |
| `research` | "Find ideas for X", "What are others doing about Y?" Web and connected tools. | No |
| `project-setup` | Set up a repo with the agent kit (no `AGENTS.md` or `docs/project.md` yet). | Yes |
