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
| LLM round trip (shared Qwen), tone move | not benchmarked — one AI move took 1.6 s from a dev container (2026-12-25), far above the engine cost |
| Tone-move input prompt | **262.6 tokens**, down from 434.6 — a 171.9-token cut, measured 2026-09-19 |

Ranking and eval measured over 7 positions (4-48 legal moves each), 200 runs
apiece, Python 3.14 on an Apple M4. Both are pure-Python and search-free, so
per-move engine cost is negligible next to the network call.

The prompt figure is the provider's own `usage.prompt_tokens`, averaged over 60
live calls across 20 frozen positions — 40 on the old prompt, 20 on the new one.
It was measured on the previous provider, before the move to the shared Qwen.
`plans/machine-readable-move-prompt.md` has the method and the tone-parity check
that went with it. Output tokens are unchanged; only the input side was touched.
To re-run it: it makes 60 calls to the shared LLM, which other apps use, and
spends money on a judge CLI. So it is skipped by default. Ask before running it.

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
3. Those candidates plus board context are sent to the LLM: **Qwen
   (`qwen4-35b-a3b`)**, served by llama.cpp on homeserver and reached over
   Tailscale in production. It returns the move whose character best fits the
   phrase and an updated tone.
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
  homeserver's shared llama.cpp server (Qwen), which speaks the OpenAI API. In
  production the backend reaches it over Tailscale.
- **Frontend** — React 19 + Vite, `react-chessboard`, `chess.js`, `socket.io-client`.
- **Infra** — Docker Compose with three services (`db`, `backend`, `frontend`);
  in production a Caddy reverse proxy fronts the app with automatic HTTPS.

## Running Locally

Requires Docker and an OpenAI-compatible LLM. On homeserver that is the shared
Qwen. It needs no key.

```bash
cp .env.example backend/.env   # then set LLM_BASE_URL if needed (below)
docker compose up --build      # → http://localhost:8080
```

Where the backend finds the LLM (`LLM_BASE_URL`):

- Backend run from a shell on homeserver: leave it unset. The default,
  `http://127.0.0.1:8080/v1`, is the shared LLM.
- Backend in a Compose container on homeserver: set
  `LLM_BASE_URL=http://10.0.2.2:8080/v1` in `backend/.env`. Inside a container,
  `127.0.0.1` is the container itself.

On homeserver, `docker compose up` cannot bind `127.0.0.1:8080`: the LLM owns
that port. Run the backend from a shell instead (`docs/gotchas.md`).

The LLM is shared with other apps on homeserver. Every AI move, tone move and
explanation calls it. Play normally, but run no load or speed tests against it.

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

There is no LLM key. The shared server checks none. `llm.py` sends a fixed
placeholder, `not-needed`, and never reads `OPENAI_API_KEY`.

`llm.py` reads the `LLM_*` values once, at import, so the backend must restart
to pick up a change. A backend run from a shell imports `llm.py` before it
loads `backend/.env`, so set them in the shell there.

- `LLM_BASE_URL` — the LLM's OpenAI-compatible base URL. Default
  `http://127.0.0.1:8080/v1` (the shared LLM, from a shell on homeserver).
  Compose dev on homeserver: `http://10.0.2.2:8080/v1`. Production: required.
  It lives in the box's root `.env` (`<DEPLOY_DIR>/.env`, gitignored), and
  `docker-compose.prod.yml` hands it to the backend. If it is unset or empty,
  every compose call there fails before any container changes. It is
  `http://<homeserver tailnet IP>/v1` and never goes in git.
- `LLM_MODEL` — default `qwen4-35b-a3b`.
- `LLM_REASONING_EFFORT` — default `off`. The server takes `off`, `low`, `high`
  and `xhigh`. Unset there means `high`, which is slow, so `llm.py` always
  sends it.
- `DATABASE_URL` — overridden in compose to point at the `db` service.
- Optional tuning: `LLM_TIMEOUT` (default 30 s), `LLM_MAX_TOKENS` (default
  `400` — the output ceiling per call; too low truncates the reply into invalid
  JSON), `LLM_MAX_RETRIES` (default 3, capped at 3), `LLM_BACKOFF_BASE`,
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
2. `docker compose build`, with `docker-compose.prod.yml` turned on
   (`COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml`). Compose reads
   `LLM_BASE_URL` from the root `.env`. If it is unset or empty, this step fails
   and nothing changes. A failed build changes nothing that is running either;
3. start `db` if it is down, without replacing it, and wait for it;
4. apply `backend/schema.sql` (safe to re-run);
5. `docker compose up -d`. A changed `LLM_BASE_URL` changes the backend's
   config, so this recreates the backend;
6. health check: `GET http://127.0.0.1:8080/api/sessions/deploy-healthcheck`
   must answer `404` (nginx, backend and a database query all worked).

The deploy makes no AWS call on the box and keeps no key.

If a step fails, the job goes red with the box's output. Nothing rolls back. A
missing `LLM_BASE_URL`, a failed build or a failed schema step leaves the old
containers serving. A failed step 5 or 6 may leave new containers up but
unhealthy. Fix it on `main`; the next deploy re-runs every step. A box whose
`main` has local commits or changes fails at the merge and is left as it was.

Deploy logs are public in the Actions tab if the repo is public. They hold no
secrets and no private host names: the scripts never print `backend/.env`, the
root `.env`, `LLM_BASE_URL`, the environment, compose config or container logs.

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

#### The LLM over Tailscale (admin, before merging)

The backend's LLM calls go to homeserver's shared Qwen over Tailscale. The EC2
box joins the tailnet and only dials out. homeserver forwards TCP port 80 on
its tailnet address to the LLM with `tailscale serve`. Plain HTTP is fine
here: Tailscale's WireGuard tunnel encrypts the traffic between the two
machines. The Tailscale policy is the only access control: the LLM has no key.

These steps need `sudo` on homeserver, the Tailscale admin console and the
EC2 box. Agents cannot do them. Use placeholders as written here, and never
put a real machine name, tailnet name or tailnet IP in git: the repo is public.

Do steps 1-5 **before** merging the change that adds this. Steps 6-7 come after.

1. **Serve the LLM on homeserver.** As the admin account:

   ```bash
   sudo tailscale serve --bg --tcp=80 tcp://127.0.0.1:8080
   tailscale serve status
   ```

   This is a plain TCP forward: tailnet port 80 goes to the LLM on
   `127.0.0.1:8080`, in the background. `status` must show only TCP port 80
   to `127.0.0.1:8080`, tailnet only, with no web handlers and no Funnel.
   Why not HTTPS or `--http`: HTTPS needs a certificate for the MagicDNS name,
   and the `--http` mode routes by the Host header, so a request to the bare
   IP gets a 404. The URL is always `http://<homeserver tailnet IP>/v1`.
2. **The access policy** (Tailscale admin console → Access controls). It is
   already set, in grants form:

   ```json
   {
     "tagOwners": {
       "tag:phonetic-ec2": []
     },
     "hosts": {
       "homeserver": "<homeserver tailnet IP>"
     },
     "grants": [
       {"src": ["tag:phonetic-ec2"], "dst": ["homeserver"], "ip": ["tcp:80"]},
       {"src": ["autogroup:member"], "dst": ["*"], "ip": ["*"]}
     ]
   }
   ```

   Type the real tailnet IP in the console only, never in a file in this repo.
   The `hosts` entry must hold that real IP: a policy `tests` block that names
   `homeserver` fails with "unknown user or host" until it does. The first
   grant lets the EC2 box reach homeserver on port 80 and nothing else. The
   second keeps your own devices' access. An empty `tagOwners` list means only
   admins, or an auth key an admin makes, can apply the tag.

   - **Warning:** the default policy allows everything. Under it, every device
     on the tailnet can use the LLM, and reach the EC2 box too.
   - **Warning:** when you replace the default, keep the `autogroup:member`
     grant (or one like it). Without it you lock your own devices out.
3. **Put EC2 on the tailnet.** In the admin console, make a one-off auth key
   tagged `tag:phonetic-ec2`. Install Tailscale on the box (Tailscale's Linux
   install docs), then:

   ```bash
   sudo tailscale up --auth-key=<one-off tagged auth key>
   ```

   The flag was checked against `tailscale up --help` of Tailscale 1.106.6.
   A tagged device has key expiry off by default. Then check the host itself
   reaches the LLM; this prints only the HTTP status, and must print `200`:

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' http://<homeserver tailnet IP>/v1/models
   ```

   **Key expiry on homeserver.** homeserver is a user-owned, untagged device,
   so its node key expires after 180 days unless the admin turns expiry off
   for it (admin console → Machines → homeserver → Disable key expiry). If it
   expires, the tunnel drops and every AI move silently becomes an engine move.
4. **Set it on EC2 before merging.** Add one line to `<DEPLOY_DIR>/.env` (the
   root `.env`, next to `docker-compose.yml`; gitignored):

   ```
   LLM_BASE_URL=http://<homeserver tailnet IP>/v1
   ```

   Edit it as the clone's owner with an editor (for example `nano .env`). That
   creates the file only if it is absent. Never overwrite it: Compose may
   already read other values from it. Check, from `<DEPLOY_DIR>`:
   `grep -c '^LLM_BASE_URL=http://' .env` must print `1`.

   Then check that a container on the stack's network reaches the LLM, the way
   the backend will. It prints only the HTTP status. Find the network's name
   with `sudo docker network ls` (it is `<project>_default`, where `<project>`
   is the clone folder's name):

   ```bash
   sudo docker run --rm --network <project>_default \
     -e U='http://<homeserver tailnet IP>/v1' python:3.12-slim \
     python -c "import os, urllib.request as r; print(r.urlopen(os.environ['U'] + '/models', timeout=10).status)"
   ```

   It must print `200`. The URL holds an IP, so there is no DNS lookup to go
   wrong inside the container. If the host's `curl` in step 3 works but this
   does not, the container's traffic is not reaching the box's tailnet
   interface: check the box's firewall rules for Docker's bridge network.
5. **Clear old LLM settings on EC2 before merging.** Compose loads the box's
   `backend/.env` into the backend, and its values beat the new defaults (an
   old model name would reach llama.cpp). From `<DEPLOY_DIR>`:

   ```bash
   grep -oE '^(LLM_MODEL|LLM_REASONING_EFFORT|LLM_MAX_TOKENS|LLM_TIMEOUT|LLM_MAX_RETRIES)=' backend/.env
   ```

   It prints names only, never values. Delete each line it names, with an
   editor. Run it again: it must print nothing. Keep the file: Compose still
   reads it.
6. **Merge.** The deploy runs. If it fails on a missing `LLM_BASE_URL`, nothing
   changed: fix the root `.env` and re-run the job.
7. **Check it works.** On the box, from `<DEPLOY_DIR>`:

   ```bash
   sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T backend \
     python -c "import os, urllib.request as r; print(r.urlopen(os.environ['LLM_BASE_URL'] + '/models', timeout=10).status)"
   ```

   It must print `200`. Then play one single-player move against the AI and
   see its chat line. A fallback move, which the engine picks when the LLM
   fails, has no chat line.

**To change the URL later**, edit the line in the root `.env` and re-run the
deploy. `up -d` sees the changed config and recreates the backend. To force a
recreate by hand, from `<DEPLOY_DIR>`:

```bash
sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-deps --force-recreate backend frontend
```

The frontend is recreated too, because its nginx looks up the backend only
when it starts. Open games lose their connection for a few seconds, then
reconnect.

**After a reboot** of the EC2 box nothing starts on its own (the services have
no restart policy). Re-run the `deploy` job of the latest `ci` run on `main`
(Actions tab → that run → Re-run jobs). An older run fails its `HEAD` check.
Never start the stack with a bare `docker compose up -d` on the box: without
the production file, the backend uses the dev default URL, finds no LLM, and
every AI move is an engine move. After a reboot of homeserver, check
`tailscale serve status` there: the `--bg` setting should persist.

#### Retiring the Groq key

Optional cleanup, as admin, once step 7 works. Nothing reads the old key any
more.

1. Systems Manager → Parameter Store: delete the `/phonetic-chess/GROQ_API_KEY`
   parameter.
2. IAM → Roles → the instance role: delete the inline policy statement that
   allows `ssm:GetParameter` on that parameter. Keep the
   `AmazonSSMManagedInstanceCore` managed policy: Run Command needs it.
3. On the box, from `<DEPLOY_DIR>`: `grep -c '^GROQ_API_KEY=' backend/.env`
   counts the old key line without printing it. If it prints `1`, delete that
   line with an editor.
4. On the box: `sudo rm -rf /run/phonetic-chess` (the old tmpfs key folder; a
   reboot clears it too).
5. In the Groq console, delete the key.

## Cost & Abuse Protection

Roughly **~$14/mo** (EC2 `t4g.small` + 20 GB gp3 + attached Elastic IP), plus the
domain. The LLM has no per-token bill: it runs on homeserver. But it is shared
with other apps there, so a flood of LLM calls slows them all. Run no load or
speed tests against it. Key protections:

- **Shared LLM** — every tone move, AI move and explanation calls it. When it is
  down or slow, AI turns fall back to an engine move, and a tone move or an
  explanation shows a friendly "try again".
- **AWS Budgets + Cost Anomaly Detection** — alert (and optionally auto-stop EC2)
  on unexpected spend.
- **App-level rate limiting** (Flask-Limiter behind the proxy) is the recommended
  next hardening step to cap per-IP game creation and LLM calls.
- Release the Elastic IP and delete orphan EBS volumes when decommissioning.
