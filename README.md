# Phonetic Chess

A two-player web chess app with a twist: instead of (only) moving pieces, each
side can **type a short phrase describing the mood or intent** of their next
move, and an LLM picks the actual chess move that best matches that tone — chosen
from a list of engine-vetted candidates. Players can also just drag pieces
normally; the tone-based path is the novel feature.

It runs on a home server as a Docker Compose stack, with the AI on a shared,
self-hosted Qwen model (see Deployment).

## Benchmarks

- **Every move played is legal — 100%, never "usually."** The LLM's chosen UCI is
  checked against `python-chess`'s full legal-move set for the position before
  anything is applied; an out-of-set answer is rejected and re-asked up to
  `LLM_MAX_RETRIES` (3), and a run that never returns a legal move fails the
  request rather than playing something. Sunfish ranks and trims the candidate
  list the model is shown — it does not do the legality check.

| Measured | Result |
|---|---|
| Illegal moves reaching the board | **0 of 174,983** candidates ranked across 200 random games |
| Sunfish candidate ranking (`rank_moves`) | 0.13 ms median, 0.17 ms p95 |
| Sunfish static eval (`evaluate`) | 0.02 ms median, 0.03 ms p95 |
| LLM round trip, tone move | not benchmarked — dominates the above by ~3 orders of magnitude |
| Tone-move input prompt | **262.6 tokens**, down from 434.6 — a 171.9-token cut, measured 2026-09-19 |

Ranking and eval measured over 7 positions (4-48 legal moves each), 200 runs
apiece, Python 3.14 on an Apple M4. Both are pure-Python and search-free, so
per-move engine cost is negligible next to the network call.

The prompt figure is the provider's own `usage.prompt_tokens`, averaged over 60
live calls across 20 frozen positions — 40 on the old prompt, 20 on the new one.
It was measured on the previous hosted model, before the move to the shared
Qwen; the prompt itself is unchanged.
`plans/machine-readable-move-prompt.md` has the method and the tone-parity check
that went with it. Output tokens are unchanged; only the input side was touched.
To re-run it (60 calls to the shared LLM, which other apps use, plus a paid
judge CLI, so it is skipped by default; ask before running it):

```bash
(cd backend && LLM_LIVE=1 JUDGE_LIVE=1 JUDGE_CLI=codex \
    .venv/bin/pytest -q tests/test_machine_readable_move_prompt_live.py)
```

`LLM_LIVE=1` allows the provider calls, `JUDGE_LIVE=1` allows the tone judge, and
`JUDGE_CLI` picks the judge binary — Codex only today, see `docs/gotchas.md`.
Results land in `backend/.benchmark-results/machine-readable-move-prompt/<run-id>/`,
which is local output and not committed.

## How It Works

1. A player types something like *"play it safe"* or *"go for the throat."*
2. The backend ranks every legal move with a vendored **Sunfish** static eval and
   takes up to eight candidates.
3. Those candidates plus board context are sent to **Qwen (`qwen4-35b-a3b`)**, a
   self-hosted llama.cpp server with an OpenAI-compatible API, which returns the
   move whose character best fits the phrase and an updated tone.
4. The move is applied, persisted, and broadcast to both players over WebSockets;
   either player can press "?" to ask for its explanation. The answer is saved
   with the move and reused on later requests.
5. Committed LLM moves are logged to Postgres for personal analysis, including
   their retries, latency and token counts. Failed or rolled-back moves create
   no new analysis rows. Logging can fail without changing the game. Metrics
   come out of a `llm_call_metrics` view; there is no dashboard, just SQL.

Single player: `POST /sessions` with `{"color": ..., "opponent": "ai"}` gives the
other seat to the AI. The AI moves in the background after each human move, with
the game's one mood as its phrase: one LLM call per AI move. `POST
/sessions/<sid>/ai-turn` with `{"playerToken": "..."}` asks it to move when it is
its turn; the client sends it after joining the room.

`POST /sessions/<sid>/moves/<ply>/explain` takes `{"playerToken": "..."}` and
returns `intent` and `rationale`. The move's `player_text`, `pre_move_fen`, and
`prior_tone` are saved atomically in `moves`; the cached answer also lives there.
Manual and old moves without saved context return `explanation_unavailable`.
The game and explanation feature never read analysis tables. Request counts,
explanation usage and latency are optional copies in `llm_calls`.

The candidate list is advisory — the model may pick any legal move — so it can
choose a slightly "off" move when that better fits an unusual tone, while the
suggestions keep things sound.

## Stack

- **Backend** — Python 3, Flask + Flask-SocketIO, PostgreSQL (psycopg 3),
  `python-chess` for rules, vendored Sunfish for evaluation, OpenAI SDK pointed at
  the shared LLM's OpenAI-compatible endpoint (`LLM_BASE_URL`).
- **Frontend** — React 19 + Vite, `react-chessboard`, `chess.js`, `socket.io-client`.
- **Infra** — Docker Compose (`compose.yaml`) with four services: `db`, a one-shot
  `migrate`, `backend`, `frontend`. It runs on the home server as a client stack,
  reachable only on localhost.

## Dev run (test the whole stack before it ships)

Every change that touches the stack or the LLM call is run as the `dev` user,
on dev's own port, against the shared Qwen, before its pull request. It reaches
`main` only when the pull request is merged; then homeserver deploys it (see
Deployment).

Requires Docker (dev's rootless Docker on homeserver) and a root `.env` with
`DB_PASSWORD` and `LLM_API_KEY` (copy `.env.example`; it is gitignored).
`LLM_API_KEY` is dev's own key for the shared LLM, from the admin account: never
the deployed stack's key. Until both are set, `up` refuses to start.

```bash
cp .env.example .env    # then set DB_PASSWORD (openssl rand -hex 24) and LLM_API_KEY (dev's own)
docker compose -f compose.yaml -f compose.dev.yaml up -d --build   # → http://127.0.0.1:8091
docker compose -f compose.yaml -f compose.dev.yaml down
```

`compose.dev.yaml` changes four things for dev: its own port (`127.0.0.1:8091`;
the deployed stack holds 8090), a named volume instead of `/data/clients` (dev
cannot write there), the LLM at `http://10.0.2.2:8080/v1` (the host as seen from
a rootless container), and no external `llm-phonetic-chess` network (dev's
Docker has none). Never rename it `compose.override.yaml`: Compose loads that
file on its own, and the deployed stack would pick it up.

Then play a short single-player game through `http://127.0.0.1:8091` and check
that the AI's move came from the LLM: its `llm_calls` row has `outcome = 'ok'`,
and the move has an AI chat line or tone summary (an engine fallback leaves both
empty).

The backend has no host port: nginx in the frontend container proxies `/api`
and `/socket.io` to it on the compose network.

Vite bakes `VITE_API_BASE` and `VITE_SOCKET_URL` into the bundle at build time, so
frontend changes only appear after a rebuild — `up` without `--build` keeps
serving the old assets.

For frontend-only dev with hot reload: `cd frontend && npm run dev` (the backend
can run separately via `cd backend && python application.py` on port 5001,
reading `backend/.env`; its default `LLM_BASE_URL` is the shared LLM at
`http://127.0.0.1:8080/v1`).

### Applying a schema change

There is no migration runner. The `migrate` service applies `backend/schema.sql`
on every `docker compose up`, in one transaction (`psql -1`), before the backend
starts. So a deploy carries a schema change to the deployed stack's database,
and a dev run to dev's.

`schema.sql` is safe to re-run and keeps existing data. Tables, columns and
indexes are only ever added. Constraints, functions, triggers and the `llm_call_metrics` view
are recreated each run, since `CREATE TABLE IF NOT EXISTS` cannot update them.
The `ALTER TABLE ... CONSTRAINT` lines take short locks, so a deploy can wait
briefly behind a move in progress.

## Tests

Two suites, both runnable from a checkout. The backend needs a virtualenv with
`requirements-dev.txt`; the frontend needs `npm install`.

```bash
# setup
(cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt)
(cd frontend && npm install)

# fast — unit tier only, no database
(cd backend && .venv/bin/pytest -q -m "not integration")
(cd frontend && npm test)

# full — includes the Postgres-backed tier
backend/scripts/testdb.sh up
(cd backend && .venv/bin/pytest -q)
(cd frontend && npm test)
backend/scripts/testdb.sh down
```

`backend/scripts/testdb.sh` starts a throwaway Postgres on **127.0.0.1:55432**
(CI: `TESTDB_PORT=auto`, a Docker-picked port), never the compose `db` service, so test data cannot touch the development volume.
It builds `backend/db.Dockerfile` when the Docker daemon is reachable and
otherwise falls back to a local `initdb` cluster under `TMPDIR` (needs
postgres 16 on `PATH`). Point the tier somewhere else with `TEST_DATABASE_URL`.
With `TESTDB_PORT=auto` (Docker only), Docker picks a free port and `up` prints
one `TEST_DATABASE_URL=...` line; CI appends it to `$GITHUB_ENV`. If 55432 is
busy on your machine: `export "$(TESTDB_PORT=auto backend/scripts/testdb.sh up)"`.

Tests marked `integration` are the only ones that need a database; `-m "not
integration"` runs with none present.

On homeserver the host has no Python venv and no Node, so the same commands run
in Docker with CI's images (`docs/project.md`, Verify on homeserver, has the
exact lines): the backend suite in `python:3.12-slim` on the test database's
network, and the frontend in `node:20-alpine`.

## Environment Variables

The stack reads one `.env` file next to `compose.yaml` (never committed;
`.env.example` is the template). The backend gets the whole file through
`env_file`, and Docker reads it only at container start: change it, then
recreate the backend.

- `DB_PASSWORD` (required) — the Postgres password. URL-safe (hex), since it goes
  into `DATABASE_URL`.
- `LLM_API_KEY` (required) — this app's key for the shared LLM, which checks a
  key per app. `docker compose up` refuses to start without it. The deployed
  stack uses the app's own key; a dev run uses dev's own key. Outside Docker an
  unset key becomes a placeholder, only so the SDK starts.
- `LLM_BASE_URL` — set by the compose files: `http://llm:8080/v1` in the deployed
  stack, `http://10.0.2.2:8080/v1` in a dev run. Default outside Docker:
  `http://127.0.0.1:8080/v1`.
- `DATABASE_URL` — set by `compose.yaml` from `DB_PASSWORD`.
- Optional tuning: `LLM_MODEL` (default `qwen4-35b-a3b`), `LLM_REASONING_EFFORT`
  (default `off`; `low`, `high` or `xhigh` turn thinking on, which is slow),
  `LLM_TIMEOUT` (default 30), `LLM_MAX_TOKENS` (default `400` — the output
  ceiling per call; too low truncates the reply into invalid JSON),
  `LLM_MAX_RETRIES`, `LLM_BACKOFF_BASE`, `IDLE_TTL_SECONDS`.

## Deployment

The app runs only on the home server, as a client stack run by root through
`sudo deploy-app`, from `/srv/stacks/phonetic-chess` (root-owned, mode 700). It
is reachable only on `127.0.0.1:8090` there; nothing is published beyond
localhost. Its backend reaches the shared LLM over its own internal network,
`llm-phonetic-chess`, with its own key.

How a change ships:

1. Build and test it as `dev`: the Verify commands (`docs/project.md`), then a
   dev run with one AI move through Qwen (above).
2. Open a pull request. CI (`.github/workflows/ci.yml`, one job, `test`) runs the
   suites. It deploys nothing and holds no secrets.
3. The owner merges it to `main`.
4. On homeserver, `deploy-watch` (a timer, once a minute) sees the new commit on
   `main`, waits for every CI check to be green, and runs
   `sudo deploy-app phonetic-chess <sha>`. That checks out the exact commit and
   runs `docker compose up -d --build --remove-orphans`; `migrate` re-applies
   the schema before the backend starts. deploy-watch holds a lock, so one
   deploy runs at a time. Nothing rolls back on its own: fix forward, or
   `sudo deploy-app phonetic-chess <old-sha>`.

### One-time setup (the admin account with sudo)

Steps 1-3 prepare the server and can run before a merge. Step 4 deploys
`origin/main`, so it runs only after the pull request that changes
`compose.yaml` is merged. A step whose result already exists is skipped.

First, the server runbook must already have done these (they are not in this
repo):

- the internal Docker network `llm-phonetic-chess` exists, with the LLM
  container on it under the alias `llm`;
- this app's key is in llama-server's key file;
- `/srv/stacks` exists, root-owned, mode 700, and `/data/clients` is root-owned.

1. Clone the stack folder as root, and lock it down. `deploy-app` checks out
   commits here as root: nobody edits or commits in it.

   ```bash
   sudo git clone https://github.com/yoman321/phonetic-chess.git /srv/stacks/phonetic-chess
   sudo chmod 700 /srv/stacks/phonetic-chess
   ```
2. Write its `.env`. If it is missing, start from the template (the `test`
   keeps an existing `.env`, and its `DB_PASSWORD`, from being overwritten),
   then edit it:

   ```bash
   sudo test -e /srv/stacks/phonetic-chess/.env || sudo install -m 600 /srv/stacks/phonetic-chess/.env.example /srv/stacks/phonetic-chess/.env
   sudoedit /srv/stacks/phonetic-chess/.env
   sudo chmod 600 /srv/stacks/phonetic-chess/.env
   ```

   Add the line `LLM_API_KEY=<this app's key>` (an `.env.example` from before
   this change has no such line). On a fresh install, set a new
   `DB_PASSWORD` (`openssl rand -hex 24`). If a stack ever ran under the old
   service user, its database needs that stack's old `DB_PASSWORD`, unchanged:
   Postgres set it when the data folder was made and ignores later changes.
   Copy it from the old stack folder's `.env` if that still exists. If the data
   folder holds data and the old password is lost, stop and ask the owner.
3. Make the data folder, only if it is missing (root-owned, empty; nothing is
   migrated):

   ```bash
   sudo install -d /data/clients/phonetic-chess/pg
   ```

   If it already exists, leave it: never delete, re-init or `chown -R` it. If
   the first `up` logs a permission error on the data folder, stop and ask the
   owner.
4. Check that port 8090 is free (this must print nothing), then deploy:

   ```bash
   ss -ltn | grep ':8090 '
   sudo deploy-app phonetic-chess
   ```
5. Let deploy-watch take over. Add this line with `sudoedit /etc/homeserver-pipeline/projects.conf`
   (skip if it is already listed):

   ```
   phonetic-chess  yoman321/phonetic-chess  main  yes  http://127.0.0.1:8090/  -
   ```

   The health URL checks nginx only: it answers 200 even with the backend
   down. Check the backend yourself after a deploy (step 7).
6. Open it from your own computer through an SSH tunnel, then browse to
   http://localhost:8090:

   ```bash
   ssh -N -L 8090:127.0.0.1:8090 <your-ssh-alias>
   ```
7. First-deploy checklist. The deployed stack is the first to use
   `llm-phonetic-chess`, the `/data/clients` folder, `http://llm:8080/v1` and
   this app's key (a dev run swaps all four), so check:
   - `deploy-app`'s closing `docker compose ps` shows `db` healthy and
     `backend` and `frontend` up;
   - `migrate` exited 0 — plain `ps` hides exited containers:

     ```bash
     sudo docker compose -f /srv/stacks/phonetic-chess/compose.yaml ps -a
     ```
   - the page loads on 8090;
   - one single-player game: the AI moves and says a chat line (an engine
     fallback says nothing). That one move proves the network, the `llm` alias
     and the key at once.

Never run `docker compose config` on the stack folder: it prints the `.env`
values, secrets included.

## Cost & Abuse Protection

The home server and the shared LLM have no per-call bill. The LLM is shared with
other apps, so heavy use slows them down: no load or speed tests against it.
The move-prompt benchmark's judge CLI is the one paid call left (see Benchmarks).

- **App-level rate limiting** (Flask-Limiter) is the recommended next hardening
  step to cap game creation and LLM calls.
- The backend API has no auth. It has no host port; inside homeserver, only its
  own stack and the LLM container (on `llm-phonetic-chess`) share a network
  with it.
