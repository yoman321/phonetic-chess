# Phonetic Chess

A two-player web chess app with a twist: instead of (only) moving pieces, each
side can **type a short phrase describing the mood or intent** of their next
move, and an LLM picks the actual chess move that best matches that tone — chosen
from a list of engine-vetted candidates. Players can also just drag pieces
normally; the tone-based path is the novel feature.

**Live:** https://phoneticchess.duckdns.org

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
| LLM round trip (Groq), tone move | not benchmarked — dominates the above by ~3 orders of magnitude |
| Tone-move input prompt | **262.6 tokens**, down from 434.6 — a 171.9-token cut, measured 2026-09-19 |

Ranking and eval measured over 7 positions (4-48 legal moves each), 200 runs
apiece, Python 3.14 on an Apple M4. Both are pure-Python and search-free, so
per-move engine cost is negligible next to the network call.

The prompt figure is the provider's own `usage.prompt_tokens`, averaged over 60
live calls across 20 frozen positions — 40 on the old prompt, 20 on the new one.
`plans/machine-readable-move-prompt.md` has the method and the tone-parity check
that went with it. Output tokens are unchanged; only the input side was touched.
To re-run it (it spends money on Groq and on a judge CLI, so it is skipped by
default):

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
3. Those candidates plus board context are sent to **Groq (Qwen3.8 27B)**, which
   returns the move whose character best fits the phrase and an updated tone.
4. The move is applied, persisted, and broadcast to both players over WebSockets;
   either player can press "?" to ask for its explanation. The answer is saved
   with the move and reused on later requests.
5. Committed LLM moves are logged to Postgres for personal analysis, including
   their retries, latency and token counts. Failed or rolled-back moves create
   no new analysis rows. Logging can fail without changing the game. Metrics
   come out of a `llm_call_metrics` view; there is no dashboard, just SQL.

Single player: `POST /sessions` with `{"color": ..., "opponent": "ai"}` gives the
other seat to the AI. The AI moves in the background after each human move, with
the game's one mood as its phrase: one Groq call per AI move. `POST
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
  Groq's OpenAI-compatible endpoint.
- **Frontend** — React 19 + Vite, `react-chessboard`, `chess.js`, `socket.io-client`.
- **Infra** — Docker Compose with three services (`db`, `backend`, `frontend`);
  in production a Caddy reverse proxy fronts the app with automatic HTTPS.

## Running Locally

Requires Docker and a `GROQ_API_KEY`.

```bash
cp .env.example backend/.env   # then paste your GROQ_API_KEY
docker compose up --build      # → http://localhost:8080
```

Compose publishes the frontend on `127.0.0.1:8080` only — not on port 80 and not
on a public interface — because in production Caddy is the sole public face and
reverse-proxies to it. The backend is `expose`d on 5001 inside the compose
network with no host port; nginx in the frontend container proxies `/api` to it.

If the image build fails under BuildKit (seen on macOS), disable it:

```bash
DOCKER_BUILDKIT=0 docker compose up --build
```

Vite bakes `VITE_API_BASE` and `VITE_SOCKET_URL` into the bundle at build time, so
frontend changes only appear after a rebuild — `docker compose up` without `--build`
will keep serving the old assets.

For frontend-only dev with hot reload: `cd frontend && npm run dev` (the backend
can run separately via `cd backend && python application.py` on port 5001).

### Applying a schema change

There is no migration runner. `db.Dockerfile` bakes `backend/schema.sql` into the
initdb scripts, which run only on an empty volume — so the file reaches a fresh
database and nothing else. For a database that already has data:

```bash
psql "$DATABASE_URL" -f backend/schema.sql
```

`schema.sql` is safe to re-run and keeps existing data. Tables, columns and
indexes are only ever added. Constraints, functions, triggers and the `llm_call_metrics` view
are recreated each run, since `CREATE TABLE IF NOT EXISTS` cannot update them —
so the view is briefly absent mid-run and a query against it right then will
fail.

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

## Environment Variables

- `GROQ_API_KEY` (required) — set in `backend/.env`. Read once at import
  (`llm.py:11`), so the backend must restart to pick up a change.
- `DATABASE_URL` — overridden in compose to point at the `db` service.
- Optional tuning: `LLM_MODEL` (default `qwen/qwen3.8-27b`), `LLM_REASONING_EFFORT`
  (default `none`; set to `default` to enable thinking mode), `LLM_TIMEOUT`,
  `LLM_MAX_TOKENS` (default `400` — the output ceiling per call; too low
  truncates the reply into invalid JSON), `LLM_MAX_RETRIES`, `LLM_BACKOFF_BASE`,
  `IDLE_TTL_SECONDS`.

## Production Deployment

The app runs over HTTPS at **https://phoneticchess.duckdns.org**, deployed via:

- **EC2** — a single `t4g.small` instance (Amazon Linux 2023) running the Docker
  Compose stack.
- **Elastic IP** — a fixed public IP attached to the instance.
- **DuckDNS** — `phoneticchess.duckdns.org` points at the Elastic IP.
- **Caddy** — reverse proxy in front of the app that automatically provisions and
  renews a Let's Encrypt certificate, giving HTTPS with no manual cert management.

### Automatic deploys (CI/CD)

A deploy pulls the new code and rebuilds the Docker containers on the box that
already exists. It never creates or changes the EC2 machine itself.

`.github/workflows/ci.yml` has two jobs:

- **`test`** runs on every pull request and every push to `main`: the backend
  suite on a throwaway Postgres, a check that no database test was skipped
  (`backend/scripts/check_skips.py`), then frontend tests, lint and build.
- **`deploy`** runs after `test` passes, only on a push to `main`, and only when
  the repository variable `DEPLOY_ENABLED` is `true`. Until then it shows as
  skipped and the run stays green.

How a deploy reaches the box: GitHub gives the job a short-lived OIDC token. The
AWS CLI trades it for an IAM role that may only send SSM Run Command to this one
instance (`scripts/ci-deploy.sh`). No SSH, no AWS keys stored in GitHub. On the
box, as root, the command takes a lock (one deploy at a time), runs `git fetch`
and `git merge --ff-only <tested commit>` as the clone's owner, then runs
`scripts/deploy.sh`:

1. check `HEAD` is the tested commit;
2. `docker compose build` (a failed build changes nothing that is running);
3. start `db` if it is down, without replacing it, and wait for it;
4. apply `backend/schema.sql` (safe to re-run);
5. `docker compose up -d`;
6. health check: `GET http://127.0.0.1:8080/api/sessions/deploy-healthcheck`
   must answer `404` (nginx, backend and a database query all worked).

If a step fails, the job goes red with the box's output. Nothing rolls back. A
failed build or schema step leaves the old containers serving. A failed step 5
or 6 may leave new containers up but unhealthy. Fix it on `main`; the next
deploy re-runs every step. A box whose `main` has local commits or changes
fails at the merge and is left as it was.

Deploy logs are public in the Actions tab if the repo is public. They hold no
secrets: the scripts never print `backend/.env`, the environment, compose
config or container logs.

#### One-time setup (AWS console and GitHub settings)

1. **SSM on the box.** Give the instance an IAM instance profile with the
   AWS managed policy `AmazonSSMManagedInstanceCore`. Amazon Linux 2023 already
   runs the SSM agent. Check that the instance shows as online in Systems
   Manager → Fleet Manager.
2. **The clone on the box.** Note its full path (for example
   `/home/ec2-user/phonetic-chess`). As its owner, `git fetch origin main` must
   work with no password prompt, and `git status` must be clean on `main`.
   Check `docker compose version` (v2) and `flock --version` work.
   Check `sudo docker buildx version` shows 0.17 or newer: `docker compose
   build` needs it. If it is older, install a newer one, for example v0.39.1
   (the `t4g` is ARM):

   ```bash
   cd /tmp && curl -fsSLO https://github.com/docker/buildx/releases/download/v0.39.1/buildx-v0.39.1.linux-arm64 && curl -fsSLO https://github.com/docker/buildx/releases/download/v0.39.1/checksums.txt
   grep 'buildx-v0.39.1.linux-arm64$' checksums.txt | sha256sum -c -   # must say OK
   sudo install -D -m 755 buildx-v0.39.1.linux-arm64 /usr/local/lib/docker/cli-plugins/docker-buildx
   sudo docker buildx version
   ```
3. **OIDC provider.** IAM → Identity providers → Add provider → OpenID Connect.
   Provider URL `https://token.actions.githubusercontent.com`, audience
   `sts.amazonaws.com`.
4. **Deploy role.** IAM → Roles → Create role → Web identity, that provider.
   Trust policy (put in your account id):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Principal": {"Federated": "arn:aws:iam::ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"},
       "Action": "sts:AssumeRoleWithWebIdentity",
       "Condition": {"StringEquals": {
         "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
         "token.actions.githubusercontent.com:sub": "repo:yoman321/phonetic-chess:ref:refs/heads/main"
       }}
     }]
   }
   ```

   So only a run on `main` of this repo can take the role. (Repos created after
   15 July 2026, or opted in, use a `sub` with ids, like
   `repo:owner@123/repo@456:ref:refs/heads/main`. This repo is older; if the
   first deploy fails with "not authorized to perform
   sts:AssumeRoleWithWebIdentity", check the `sub` in GitHub's OIDC docs.)
5. **Role permissions.** Add this inline policy (region, account, instance id):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Effect": "Allow",
         "Action": "ssm:SendCommand",
         "Resource": [
           "arn:aws:ec2:REGION:ACCOUNT_ID:instance/INSTANCE_ID",
           "arn:aws:ssm:REGION::document/AWS-RunShellScript"
         ]
       },
       {
         "Effect": "Allow",
         "Action": "ssm:GetCommandInvocation",
         "Resource": "*"
       }
     ]
   }
   ```

   `GetCommandInvocation` only reads a command's result. Check both actions'
   resource types in AWS's Service Authorization Reference for Systems Manager
   if the console warns.
6. **Repository variables.** GitHub → Settings → Secrets and variables →
   Actions → Variables (variables, not secrets; none of these is secret):
   `AWS_ROLE_ARN` (the role's ARN), `AWS_REGION`, `EC2_INSTANCE_ID`,
   `DEPLOY_DIR` (the clone's path from step 2). Add `DEPLOY_ENABLED` = `true`
   last.
7. **Protect `main`.** Settings → Branches (or Rules): require a pull request
   and the `test` check before merging to `main`. Every push to `main` deploys.

The next push to `main` deploys. To see it, open the run in the Actions tab;
the `deploy` job prints the box's output when it ends.

## Cost & Abuse Protection

Roughly **~$14/mo** (EC2 `t4g.small` + 20 GB gp3 + attached Elastic IP), plus the
domain and capped Groq usage. EC2 is fixed-cost; the real spend risk is Groq (every
tone move hits the LLM). Key protections:

- **Groq spending cap** — set a monthly hard limit in the Groq console; when hit,
  the existing retry logic surfaces a friendly "try again" instead of running up a
  bill.
- **AWS Budgets + Cost Anomaly Detection** — alert (and optionally auto-stop EC2)
  on unexpected spend.
- **App-level rate limiting** (Flask-Limiter behind the proxy) is the recommended
  next hardening step to cap per-IP game creation and LLM calls.
- Release the Elastic IP and delete orphan EBS volumes when decommissioning.
