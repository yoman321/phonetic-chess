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

CI: `.github/workflows/ci.yml` runs the Verify commands plus the skip check on every pull request and every push to `main` (one job, `test`). It deploys nothing. On homeserver, `deploy-watch` pulls `main` once every CI check on the commit is green and runs `sudo deploy-app phonetic-chess <sha>` (`README.md`, Deployment).

Dev server and database (allowed without asking):

```bash
# dev run: whole stack as dev on 127.0.0.1:8091, AI on the shared Qwen (root .env needs DB_PASSWORD and dev's own LLM_API_KEY)
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
docker compose -f compose.yaml -f compose.dev.yaml down
(cd frontend && npm run dev)                     # frontend only, hot reload
(cd backend && .venv/bin/python application.py)  # backend only, port 5001
```

Ports: the deployed stack publishes `127.0.0.1:8090`; a dev run publishes `127.0.0.1:8091`. Port 8080 belongs to the shared LLM. The backend and the database publish no port.

Dev first: a change that touches the stack or the LLM call is run with the dev run command, and one single-player game is played through `http://127.0.0.1:8091` with an AI move from Qwen (its `llm_calls` row says `outcome = 'ok'` and matches the played move), before its pull request. The evidence goes in the pull request body. Every AI move and explanation in a dev run calls the shared LLM, which other apps use: no load tests.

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
- Dev run database: project `phonetic-chess-dev`, named volume `phonetic-chess-dev_db_data`, dev's own. Never point tests at it. Wipe it (`down -v`) only when every volume of that project came from your own dev runs.
- Production: the deployed stack's database, data under `/data/clients/phonetic-chess/pg` on homeserver (root-owned). Agents cannot reach it and never try. Each deploy re-applies `backend/schema.sql` there through the `migrate` service, in one transaction. Data from the retired cloud host was not moved (user decision, 2026-12-25).

There is no migration runner. A schema change goes in `backend/schema.sql`, which must stay safe to re-run on a database that has data: the `migrate` service runs it on every `docker compose up`. See `README.md`, "Applying a schema change".

### Routes

List the API routes:

```bash
grep -n '@bp\.\(get\|post\)' backend/controller/sessions.py
```

WebSocket events are handled in `backend/controller/sockets.py`. `docs/architecture.md` (HTTP API, WebSocket events) describes each one; keep it in step with the code.

## Stack

- Backend: Python 3 (Docker image `python:3.12-slim`; local dev has run on 3.14). Flask + Flask-SocketIO, PostgreSQL 16 through psycopg 3, `python-chess` for rules, vendored Sunfish (`backend/vendor/sunfish.py`) for ranking and eval, the `openai` SDK pointed at the shared LLM's OpenAI-compatible endpoint (`LLM_BASE_URL`; llama.cpp serving `qwen4-35b-a3b`). Code is in `backend/`: `controller/` (HTTP and socket edges) → `controller_operations/` (logic) → `queries/` (SQL only).
- Frontend: React 19 + Vite, `react-chessboard`, `chess.js`, `socket.io-client`, `react-router-dom`. Code is in `frontend/src/`, one folder per component under `modules/`.
- Infra: Docker Compose. `compose.yaml` is the deployed stack on homeserver (`db`, one-shot `migrate`, `backend`, `frontend`), built from `~/templates/client-compose.yaml`, run by root through `sudo deploy-app` from `/srv/stacks/phonetic-chess` (mode 700); `compose.dev.yaml` is dev's override for a dev run. The backend runs gunicorn with one gevent-websocket worker. CI is GitHub Actions (`.github/workflows/ci.yml`, job `test`). Deploys are pulled, not pushed: homeserver's `deploy-watch` runs `deploy-app` once CI on `main` is green. The stack's `.env` lives only in its stack folder (chmod 600) and holds `DB_PASSWORD` and this app's `LLM_API_KEY`.
- Dependencies: backend `backend/requirements.txt` (runtime) and `backend/requirements-dev.txt` (`pytest` only); the Docker image also installs `gunicorn`, `gevent` and `gevent-websocket` in `backend/Dockerfile`. Frontend `frontend/package.json`. Nothing else. Lockfiles: `backend/requirements.txt` is pinned (except `openai>=1.30,<2`); `frontend/package-lock.json`. Installed source: `backend/.venv/lib/python3.*/site-packages/` and `frontend/node_modules/`.
- Paid calls and shared load:
  - The LLM is the shared Qwen on homeserver: no per-call bill, but other client apps use it. Every AI move in a single-player game (`ai_turn`, started after a human move or by `POST /sessions/<sid>/ai-turn`), `POST /sessions/<sid>/say` and a cache miss on `POST /sessions/<sid>/moves/<ply>/explain` each call it (`backend/controller_operations/llm.py`). Tests use fakes and never reach it. No load or speed tests against it without asking.
  - `LLM_LIVE=1` with `JUDGE_LIVE=1` runs `backend/tests/test_machine_readable_move_prompt_live.py` and the move-prompt benchmark: 60 LLM calls plus a paid judge CLI (`JUDGE_CLI`). Never set them without asking.
  - Settings that raise the load: `LLM_MODEL`, `LLM_MAX_TOKENS` (default 400), `LLM_MAX_RETRIES` (default 3), `LLM_REASONING_EFFORT` (default `off`; thinking is slow and counts against `LLM_MAX_TOKENS`).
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
- Secrets are never logged and never returned by the API. `LLM_API_KEY` and the stack `.env` (including `DB_PASSWORD`) never reach a log line, an error body or the frontend bundle. A player token goes only to its own player: never into a log line or a socket broadcast. (Rewritten 2026-12-25, `plans/homeserver-qwen.md`: the old provider's key is gone.)
- Every move applied to a board is legal. An LLM answer is checked against `python-chess`'s full legal-move set for the position, never only the candidate list. An answer that is not legal is retried, and if none is legal the request fails. Nothing illegal is ever played. Exception, AI turns only: in a single-player game, when the LLM call for the AI's move raises or returns no legal answer after its retries, the AI plays the first move of `rank_moves` for the position instead, checked against the same full legal set, and the move keeps NULL explanation context. A human's move request still fails. (Approved by the user, 2026-12-15.)
- `sessions.fen` is the authoritative game state. `pgn` is display-only.
- `LLM_MAX_RETRIES` is hard-capped at 3.
- The game never reads analysis tables (`llm_calls`, `llm_call_attempts`, `llm_call_metrics`). A logging or analysis write can fail without changing a move's result or an explanation.
- Failed or rolled-back moves create no new `llm_calls` rows. `llm_calls.session_id` has no foreign key: call records outlive a deleted game.
- Manual and old moves keep NULL explanation context. Analysis data is never used to backfill it.
- The test suite only ever touches the throwaway database on 127.0.0.1:55432 (or `TEST_DATABASE_URL`). Never the compose `db` volume, never production.
- `backend/schema.sql` only adds tables, columns and indexes, and is safe to re-run on a database with data.
- `compose.yaml` publishes only the frontend, on `127.0.0.1:8090` (dev run: `127.0.0.1:8091`). `db`, `migrate` and `backend` publish no port. No host port is published beyond `127.0.0.1`. `backend` is the only service on the external network `llm-phonetic-chess`, which the server makes internal and for this app alone, with the LLM container on it as `llm`. No service joins a network named `llm`. Besides its own stack, only the LLM container shares a network with `backend`. (Rewritten 2026-12-25, `plans/per-app-llm-network.md`.)
- The backend runs one gunicorn worker. Flask-SocketIO has no message queue, so a second worker would split rooms.
- An AI chat line comes from the AI's one move call, is at most 140 characters, and never causes a retry or an extra call.
- The AI hears the human's own typed text from the move just before its ply as the JSON string `HEARD`, at most 280 characters, never from an AI row. It also gets `CHAT`: at most 5 earlier lines of the same game, oldest first, each at most 140 characters, read only from `moves`: a human row's `player_text` and an AI row's `ai_line`. And `CHAT_SUMMARY`: the latest non-NULL `chat_summary` of this game's AI rows before its ply, at most 400 characters, or null. Never an AI row's `player_text` (the mood), never another game, never an analysis table. All three are data in the user message, never instructions.
- `moves.ai_line` holds the AI's cleaned chat line, the same string its `move` event sent as `text`, or NULL when there was none. Never the mood, never backfilled.
- `moves.chat_summary` holds the AI's cleaned notes on the chat from its one move call, at most 400 characters, or NULL when the call gave none or the move was a fallback. The notes never cause a retry or an extra call, are never copied from an earlier row, and are never backfilled.
- In a single-player game the AI has one mood for the whole game, `ai_mood(sid)`, from the SHA-256 of the session id. It is never re-rolled per move and never derived from the `ai:` token or Python's `hash()`.
- At most one AI move is played per AI ply: `ai_turn` re-checks the turn under the row lock. The AI's `ai:` token never leaves the server: never returned, logged or broadcast.
- An idle game is refused, never deleted. `join_session` checks the idle deadline before it inserts the socket's connection row.
- GitHub and the CI workflow hold no secrets and no cloud credentials. CI is one job, `test`, with `contents: read`, no `id-token`, no `${{ }}` expressions, every action pinned to a full commit SHA. CI never reaches homeserver: deploy-watch pulls `main` once CI is green and runs `deploy-app`. The stack `.env` is never committed, printed, or copied into an image (`backend/.dockerignore` lists `.env`). No script, CI step or documented command in the repo prints environment, `.env`, compose config with secrets filled in, or container logs into git or a pull request (`ci.yml` is gated by a test; docs are checked by review). (Rewritten 2026-12-25, `plans/homeserver-qwen.md`, which lists the dropped clauses.)
- `compose.yaml` (the deployed stack) follows `~/templates/client-compose.yaml`: every service has `mem_limit` and `cpus`, the db port is never published, `db` data lives under `/data/clients/phonetic-chess/`, `db` carries the `backup.postgres` labels, the DB password and the LLM key (`LLM_API_KEY`) come only from `.env`, and `up` refuses to start if either is missing (`${VAR:?}`). `migrate` applies `schema.sql` in one transaction before the backend starts, on every deploy. (`compose.dev.yaml` keeps dev's data in its own named volume.) (Rewritten 2026-12-25, `plans/per-app-llm-network.md`.)
- The repo is public. Git never holds an IP address (allowed: `127.0.0.1`, `0.0.0.0`, the Docker-internal `10.0.2.2`, and the Docker bridge address `172.17.0.2` already in `plans/ci-free-port.md`), a full host name, domain or private-network name for the box, the SSH alias, the admin account's user name, or any key. The bare word `homeserver` may appear: it names the role and reaches nothing from outside. The stack folder `/srv/stacks/phonetic-chess`, the data folder `/data/clients/phonetic-chess/` and the network name `llm-phonetic-chess` may appear. The LLM URLs in git are only `http://llm:8080/v1`, `http://10.0.2.2:8080/v1` and the dev-shell default `http://127.0.0.1:8080/v1`. `backend/tests/test_public_repo.py` checks addresses and private-network words everywhere, CI included; the SSH-alias and admin-name part is checked only where `PRIVACY_EXTRA_NEEDLES` is set (the homeserver Verify run), so it is not gated in CI. (Rewritten 2026-12-25, `plans/per-app-llm-network.md`.)
- Dev first: a change that touches the stack or the LLM call is run as `dev` with the dev run command and seen playing a Qwen AI move before its pull request. A process rule, not a gate: the check is the dev-run evidence in the pull request body.

## Models

Which model runs each step of a session (`AGENTS.md` → Sessions). Each agent's model is set in its own file under `.claude/agents/`; change both together.

| Step | Who | Model |
|---|---|---|
| Plan, decide findings | `planner` | opus |
| Grade the plan | `plan-grader` | sonnet |
| Gates, build, fixes, pull request | main session | the user's own setting |
| Review the build | `build-reviewer` | sonnet |

## Skills

Reusable workflows in `.claude/skills/<name>/SKILL.md`. Claude picks one by its `description` line; typing `/<name>` forces it. Each follows `AGENTS.md`, which wins if they disagree.

| Skill | Use for | Changes code |
|---|---|---|
| `triage` | Any request; always when one message asks for several things. Picks a skill per task and decides what runs in parallel. | No |
| `feature` | Build or change behavior, plan to pull request. | Yes |
| `investigate` | "Why does X happen?", a failing test, an error. | No |
| `project-status` | "What is left?", "What blocks X?", "What next?" | No |
