# homeserver-qwen: run on homeserver, AI on the shared Qwen

_Status: frozen 2026-12-25. Risk: high._

Asked by the user: "setup the phonetci chess so that it runs from the home server, and then setup it so that it uses the qwen model on the server instead of groq". Later: "I built a pipeline recently such that testing and building runs in devs, and push to main builds it in apps", "we will shtu down the aws server, and we will just run on the home server", "replace all from aws", and "I want to add that it should be tested in devs first so that we know it works before going to prods in apps".

User decisions, 2026-12-25: retire AWS completely (no side-by-side); Qwen replaces Groq everywhere, no fallback provider; the app does not use port 8080 (the LLM owns it), it uses 8090; shelve `claude-haiku` (branch untouched). Rewriting the invariants that name AWS, Caddy, port 8080, Parameter Store or Groq is approved; each rewrite is listed below. The repo is public: nothing about reaching homeserver goes into git.

## Goal

1. **No `compose.yaml` that `deploy-app` accepts.** deploy-watch can only deploy a stack folder with a root `compose.yaml` that follows `~/templates/client-compose.yaml`.
2. **Schema changes would stop reaching the database.** Today `scripts/deploy.sh` re-runs `backend/schema.sql`; `deploy-app` only runs `docker compose up -d --build --remove-orphans`.
3. **Every AI move would fall back.** `llm.py` calls Groq. On the shared llama.cpp server today's body (`reasoning_format: "hidden"`) answers HTTP 500 "Unknown reasoning format: hidden" (measured).
4. **Dead AWS path.** The `deploy` job, `scripts/deploy.sh`, `scripts/ci-deploy.sh`, `docker-compose.prod.yml`, their tests and the AWS/Caddy/Parameter Store/Groq-billing docs describe a box being shut down.
5. **Admin steps are undocumented.** Agents cannot run `sudo`; the user needs exact one-time steps.
6. **Untested in dev.** A change must be seen working as user `dev`, on dev's own port, against Qwen, before it reaches `main` (then deploy-watch deploys to apps once CI is green, after the user merges).
7. **Public repo.** No IP, hostname, SSH alias/user or key may enter git.

**Done when**
- G1-G7 seen failing first, then pass; R1-R4 pass; Verify passes (run in Docker on homeserver and in CI).
- C1-C4 done, with their output in the PR body: dev stack config check, dev run with a live game where Qwen plays an AI move, privacy grep of the diff, SDK source read.
- `README.md`, `docs/project.md`, `docs/architecture.md`, `docs/gotchas.md`, `.env.example` describe only the homeserver setup; `handoff.md` shelves `claude-haiku` and lists the AWS cleanup the user does.

## Design

### 1. `compose.yaml` (apps) and `compose.dev.yaml` (dev)

Delete `docker-compose.yml` and `docker-compose.prod.yml`; add `compose.yaml` (`name: phonetic-chess`). Compose prefers `compose.yaml`, so never keep both. Services:

- `db`: `image: postgres:16-alpine` (no build, see 2). `POSTGRES_USER: phonetic`, `POSTGRES_DB: phonetic_chess`, `POSTGRES_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD in .env}`. Volume `/data/clients/phonetic-chess/pg:/var/lib/postgresql/data`. Labels `backup.postgres: "true"`, `backup.postgres.user: phonetic`. Healthcheck `pg_isready -h 127.0.0.1 -U phonetic -d phonetic_chess` (interval, timeout, retries as today). The `-h` matters: during first-run init the entrypoint's temporary server listens on the unix socket only, so a socket check can pass before `migrate` can reach TCP. No `ports`. `restart: unless-stopped`, `mem_limit: 512m`, `cpus: 0.5`.
- `migrate`: one-shot (see 2). `build: {context: ./backend, dockerfile: db.Dockerfile}`. `command:` is one plain string on one line (Compose splits it shell-style; G3 reads that line). `tmpfs: [/var/lib/postgresql/data]`: the postgres image declares that path a `VOLUME`, so without it each `migrate` container leaves an anonymous volume. `restart: "no"`, `mem_limit: 256m`, `cpus: 0.25`.
- `backend`: `build: ./backend`, `env_file: .env` (the stack's root `.env`, as the template does; kept so every `LLM_*` knob passes through unset when unset — listing them as `${LLM_X:-}` would hand `llm.py` empty strings, and `int("")` fails), `environment: DATABASE_URL: postgresql://phonetic:${DB_PASSWORD:?...}@db:5432/phonetic_chess`, `LLM_BASE_URL: http://llm:8080/v1`. No `command:` (worker count stays in `backend/Dockerfile`). `depends_on: migrate: condition: service_completed_successfully`. `networks: [default, llm]`, `expose: ["5001"]`, no `ports`. `restart: unless-stopped`, `mem_limit: 1g`, `cpus: 1.0`. `backend` is the only service on `llm`: `db`, `migrate` and `frontend` have no `networks:` key, so they sit on `default` only and no other stack can reach the database or nginx through `llm` (A12).
- `frontend`: build args as today, no `env_file`, no secret names. `ports: ["127.0.0.1:8090:80"]`, the only published port. `depends_on: backend: {condition: service_started, restart: true}`: nginx resolves `backend` once at start, so a recreated backend must restart it (the problem `deploy.sh` solved with `--force-recreate`). `restart: unless-stopped`, `mem_limit: 128m`, `cpus: 0.25`.
- Top level: `networks: llm: external: true`. No named volumes, no `secrets`.

Port 8090 is fixed in the file (not `${WEB_PORT}`): one less `.env` knob, and the health URL and docs can name it. Header comment: the layout is fixed because `backend/tests/test_compose_files.py` reads it as text (no YAML library; adding one is a dependency change). Comments in both compose files never name a port number.

`compose.dev.yaml` is the dev override. It must not be named `compose.override.yaml`: Compose loads that by default, and the apps stack would pick it up. Run as `docker compose -f compose.yaml -f compose.dev.yaml ...`. Using Compose 2.40.3's `!override` / `!reset` tags:
- `name: phonetic-chess-dev`.
- `frontend.ports: !override ["127.0.0.1:8091:80"]`. Dev's own port, so it never collides with apps' 8090 on the same host.
- `db.volumes: !override ["db_data:/var/lib/postgresql/data"]` and a top-level `volumes: db_data:`. Dev cannot write `/data/clients`.
- `backend.environment.LLM_BASE_URL: http://10.0.2.2:8080/v1` (a later file's map key wins), `backend.networks: !override [default]`, and top-level `networks: !reset {}`, which removes the external `llm` network. Dev's rootless Docker has no `llm` network, and an external network that does not exist fails `up`. Proven 2026-12-25 by the main session with `docker compose config --format json` (Compose 2.40.3, rootless dev) on scratch files of this shape: `!reset {}` leaves only `default`; the three `!override` lists replace; the later `LLM_BASE_URL` wins; `depends_on: backend: {condition: service_started, restart: true}` parses. C1 repeats it on the real files; if it fails, the build logs a decision, never a silent switch.
- Dev still needs a root `.env` with `DB_PASSWORD` (interpolation of `compose.yaml` runs before the override). `.env` is already gitignored.

### 2. Schema on every deploy

The `migrate` service builds `backend/db.Dockerfile` (it already holds `schema.sql` at `/docker-entrypoint-initdb.d/01-schema.sql`, and `testdb.sh` keeps using it). Command: `psql -h db -U phonetic -d phonetic_chess -v ON_ERROR_STOP=1 -1 -q -f /docker-entrypoint-initdb.d/01-schema.sql`, with `PGPASSWORD: ${DB_PASSWORD:?...}`, `depends_on: db: condition: service_healthy`. The postgres entrypoint runs a non-`postgres` command as given.

Why `db` uses the plain image: if `db` were built from `db.Dockerfile`, every schema edit would change its image and recreate the database container on deploy. Now a schema edit only rebuilds `migrate`. A fresh `/data/clients/phonetic-chess/pg` gets its schema from `migrate`, not from initdb. `up -d` starts an exited one-shot again, so each `deploy-app` re-applies the file before the backend starts; C2 proves it. `schema.sql` is unchanged and stays safe to re-run. `-1` runs the file as one transaction: its `DROP CONSTRAINT` / `ADD CONSTRAINT` pairs (lines 45-47, 105-107, 141-145) now run on every deploy, and an error between them must not leave a table without its CHECK. The file has no statement that refuses a transaction block (no `CONCURRENTLY`, no `VACUUM`); R4 shows it applies twice in one implicit transaction. Known cost (same as `deploy.sh` today): its `ALTER TABLE ... CONSTRAINT` lines take short exclusive locks and can wait behind a `say_move` row lock.

### 3. `llm.py` on Qwen

- Delete `_read_groq_key`, `GROQ_API_KEY`, `GROQ_BASE_URL`.
- `LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://127.0.0.1:8080/v1")`: the default is the shared LLM as seen from a dev shell (backend outside Docker); compose always sets it.
- `LLM_API_KEY = os.environ.get("LLM_API_KEY") or "not-needed"`: the server checks no key. The SDK raises only for `api_key=None` with `OPENAI_API_KEY` unset (`openai/_client.py:132-136`, SDK 1.109.1); an empty string passes but sends an empty bearer. A fixed placeholder for unset or empty is plainer. If a key is ever needed it lives only in the stack's `.env`.
- `LLM_MODEL` default `qwen4-35b-a3b`.
- `LLM_REASONING_EFFORT` default `off`; server values `off|low|high|xhigh`. Unset means `high` on this server (thinking on, slow), so it must be sent. `off` is measured (HTTP 200, 9 completion tokens) and is in the template's accepted list; `none` also worked but is not listed. `llm_calls.reasoning_effort` keeps recording it. Old rows keep `none`, new rows say `off`, no backfill (the column is `NOT NULL` text with no CHECK, `schema.sql:84`); `docs/architecture.md` and the PR body say so.
- Both call sites (`_pick_move_from_messages`, `explain_move_with_llm`) send `extra_body={"reasoning_effort": LLM_REASONING_EFFORT}`; drop `reasoning_format`. `max_tokens=LLM_MAX_TOKENS` (400) and `timeout=LLM_TIMEOUT` (30) unchanged.
- Rewrite the Groq comments (rate-limit bucket, withdrawn model) to say why for llama.cpp. Docstrings "Ask Groq" → "Ask the LLM".
- llama.cpp returns no `completion_tokens_details`; `add_attempt` already stores `reasoning_tokens` NULL then (R1).
- `frontend/src/modules/GameView/GameView.jsx:274`: "Groq is unavailable right now, please try again in a moment" → "The AI is unavailable right now, please try again in a moment".
- Tests moving to the new spec: `test_llm_call_log.py` (`llm.GROQ_BASE_URL` → `llm.LLM_BASE_URL`), the `extra_body` asserts in `test_move_prompt_shape.py:288` and `test_machine_readable_move_prompt.py:254` (`reasoning_format` absent), the `GROQ_API_KEY` docstring in `test_say_move_indicator.py:65`. Delete `test_groq_key_file.py` (G1 replaces it).

SDK facts the build checks in installed source (`openai>=1.30,<2`, 1.109.1 in the Docker venv): `OpenAI(api_key=None)` raises when `OPENAI_API_KEY` is unset, `""` does not (`openai/_client.py:132-136`); `extra_body` is merged into the JSON body (`openai/_base_client.py:486-493, 1861-1862`); `with_raw_response.create` takes `extra_body`; how `base_url` is normalized (trailing slash), for G1's assert (C4).

### 4. Remove the AWS path

- Delete `scripts/deploy.sh`, `scripts/ci-deploy.sh` (and the empty `scripts/` folder), `docker-compose.prod.yml`, `backend/tests/test_deploy_script.py`, `backend/tests/test_ci_deploy_script.py`. Keep `stub_bin.py` (used by `test_check_skips.py`, `test_testdb_script.py`); fix its docstring.
- `.github/workflows/ci.yml`: drop the `deploy` job and the AWS header lines. One job, `test`, unchanged. The header says homeserver's deploy-watch deploys `main` once this is green.
- `.env.example`: now the stack `.env` template: one uncommented line, `DB_PASSWORD=` (empty; URL-safe, e.g. `openssl rand -hex 24`), then commented `LLM_*` tuning and `LLM_API_KEY`. `backend/.env` is only for running the backend outside Docker.
- `frontend/index.html`: delete the `og:url`, `og:image`, `og:image:width`, `og:image:height`, `og:image:alt` and `twitter:image` tags (they point at the retired public host, and there is no public host now). `frontend/public/og-image.svg`: delete the `<text>` line naming the old host. `og-image.png` has the host baked into its pixels; it is now unreferenced and goes to `BACKLOG.md` (re-render or delete).
- Docs: `README.md` (Live link, Benchmarks wording, How It Works, Stack, Running Locally, Environment Variables, Production Deployment, Cost), `docs/architecture.md` (topology diagram, repo layout line for `llm.py`, Configuration, Deployment, Structural notes on Groq and Caddy), `docs/gotchas.md` (delete the `deploy` job, buildx, Parameter Store key and `api.groq.com` entries; make the `backend/.env` restart entry provider-neutral). `docs/project.md`: Commands, CI note, Dev server, Stack, Paid calls (LLM is shared and free, but no load tests; the judge CLI is still paid), Databases → Production, Invariants as listed below, app port 8090 and dev port 8091.

Invariant rewrites in `docs/project.md` (old → new):
- "Secrets are never logged ... `GROQ_API_KEY` never reaches a log line, an error body or the frontend bundle ..." → same rule with `LLM_API_KEY` and the stack `.env` (incl. `DB_PASSWORD`) in its place. The player-token sentence is unchanged.
- "Compose publishes the frontend on `127.0.0.1:8080` only and gives the backend no host port. Caddy is the only public face." → "`compose.yaml` publishes only the frontend, on `127.0.0.1:8090` (dev run: `127.0.0.1:8091`). `db`, `migrate` and `backend` publish no port. No host port is published beyond `127.0.0.1`. Besides its own stack, only containers on the shared `llm` Docker network can reach `backend:5001`, by the template's design; `backend` is the only service on that network."
- The CI/OIDC/`deploy.sh`/Parameter Store invariant → "GitHub and the CI workflow hold no secrets and no cloud credentials. CI is one job, `test`, with `contents: read`, no `id-token`, no `${{ }}` expressions, every action pinned to a full commit SHA. CI never reaches homeserver: deploy-watch pulls `main` once CI is green and runs `deploy-app`." Kept in adapted form, appended to that text ("never reads, prints or changes `backend/.env`" and "never prints environment, compose config or container logs" name no AWS or Groq item, so they are kept, not dropped): "The stack `.env` is never committed, printed, or copied into an image (`backend/.dockerignore` lists `.env`). No script, CI step or documented command in the repo prints environment, `.env`, compose config with secrets filled in, or container logs into git or a pull request. (`ci.yml` is gated by G5; for docs this is review-checked only.)" Dropped, each with its reason (the PR lists them): "At most one deploy at a time" — the repo has no deploy step left to serialize; deploy-watch holds a `flock` outside the repo, which README states as a fact, not a repo rule. "Off until `DEPLOY_ENABLED`" — a deploy happens only once the admin lists the project in `projects.conf` (admin step 5). "Reads `GROQ_API_KEY` from Parameter Store into a 0600 tmpfs file" — no Groq key exists.
- Kept word for word: one gunicorn worker; `schema.sql` only adds and is safe to re-run; the test suite only touches the throwaway database.

New invariants (additions):
- `compose.yaml` (the apps stack) follows the template: every service has `mem_limit` and `cpus`, the db port is never published, `db` data lives under `/data/clients/phonetic-chess/`, `db` carries the `backup.postgres` labels, the DB password comes only from `.env`. `migrate` applies `schema.sql` in one transaction before the backend starts, on every deploy. (`compose.dev.yaml` keeps dev's data in its own named volume.)
- The repo is public. Git never holds an IP address (allowed: `127.0.0.1`, `0.0.0.0`, the Docker-internal `10.0.2.2`, and the Docker bridge address `172.17.0.2` already in `plans/ci-free-port.md`), a full host name, domain or private-network name for the box, the SSH alias, the admin account's user name, or any key. The bare word `homeserver` may appear: it names the role and reaches nothing from outside (A11). The service user `apps` and its paths may appear (A4). The LLM URLs in git are only `http://llm:8080/v1`, `http://10.0.2.2:8080/v1` and the dev-shell default `http://127.0.0.1:8080/v1`. In CI, R3 checks addresses and the private-network words only; the SSH-alias and admin-name part is checked only where `PRIVACY_EXTRA_NEEDLES` is set, the homeserver Verify and C3 runs (Design 6). That part is not gated in CI. (This text avoids the word needles R3 forbids outside `plans/`.)
- Dev first: a change that touches the stack or the LLM call is run as `dev` with the dev run command and seen playing a Qwen AI move before its PR. A process rule, not a gate: the check is the C2 output in the PR body.

### 5. README admin steps (the admin account with sudo; no user or host names)

The steps run after the PR is merged to `main`: `deploy-app` checks out `origin/main`, and `main` has no `compose.yaml` before then. README says so.

1. `sudo -u apps -H git clone https://github.com/yoman321/phonetic-chess.git /home/apps/stacks/phonetic-chess`
2. `sudo -u apps -H nano /home/apps/stacks/phonetic-chess/.env` (from `.env.example`, set `DB_PASSWORD`), then `sudo -u apps chmod 600` it.
3. `sudo install -d -o apps -g apps /data/clients/phonetic-chess /data/clients/phonetic-chess/pg`. Owned by `apps`, not root: if apps' Docker is rootless, a root-owned bind mount is not writable by postgres; owned by `apps`, it works whether Docker is rootless or not (A9).
4. `ss -ltn | grep ':8090 '` must print nothing (no other stack may use 8090), then `sudo deploy-app phonetic-chess`.
5. `sudoedit /etc/homeserver-pipeline/projects.conf`, add `phonetic-chess  yoman321/phonetic-chess  main  yes  http://127.0.0.1:8090/  -`.
6. From the Mac: `ssh -N -L 8090:127.0.0.1:8090 <your-ssh-alias>`, then open http://localhost:8090.
7. First-deploy checklist (README and `handoff.md`), the proof dev cannot give (the `llm` network, the `/data/clients` bind and `http://llm:8080/v1` are first used here): `deploy-app`'s closing `compose ps` shows `db` healthy, `backend` and `frontend` up; it hides exited containers, so `sudo -u apps -H docker compose -f /home/apps/stacks/phonetic-chess/compose.yaml ps -a` shows `migrate` Exited (0); the page loads on 8090; one single-player game plays an AI move that is not a fallback (an AI chat line appears).

The health URL (A2) checks nginx only: it answers 200 with `backend` down. README and `handoff.md` say so. README also states, as a fact, that deploy-watch holds a `flock`, so one deploy runs at a time.

EC2 data is not moved; shutting AWS down, and deleting the GitHub variables `DEPLOY_ENABLED`, `AWS_ROLE_ARN`, `AWS_REGION`, `EC2_INSTANCE_ID`, `DEPLOY_DIR`, are the user's job (listed in `handoff.md`, not README).

### 6. Dev run and Verify on homeserver

`docs/project.md` and README get a "dev run" command:

```bash
# dev run: whole stack as dev on 127.0.0.1:8091, AI on the shared Qwen (root .env needs DB_PASSWORD)
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
docker compose -f compose.yaml -f compose.dev.yaml down
```

The host has no venv and no node, so Verify runs in Docker with CI's images. Documented as the homeserver form of test-full (already run on `main`: 482 passed, 11 allowed skips, `check_skips` rc 0; frontend test, lint, build rc 0): `backend/scripts/testdb.sh up` on the host (container `pc-test-db`); backend tests in `python:3.12-slim` with `--network container:pc-test-db`, the repo root mounted at `/repo` (the gates read the whole repo), workdir `/repo/backend`, venv made in the container, `TEST_DATABASE_URL=postgresql://phonetic:phonetic@127.0.0.1:5432/phonetic_chess`, then `pytest -q -rs --junitxml` and `check_skips.py`; frontend `npm ci && npm test && npm run lint && npm run build` in `node:20-alpine` (CI uses node 20). The image has no `git` and no `psql`, and no gate needs either.

Privacy needles. The admin account's user name and the SSH alias must never enter git, so R3 and C3 take them at run time from the env var `PRIVACY_EXTRA_NEEDLES` (comma-separated, matched case-insensitively), set by the session only on the command line of the homeserver Verify and C3 runs, never written to a file. Env var, not fragments: a name split into string pieces is still the name, readable by anyone who opens the test. In CI the variable is unset and R3 checks the generic patterns only, so that half of the public-repo invariant is unchecked in CI; the invariant, `handoff.md` and the PR body say so. The PR body also says the homeserver run had it set and how many needles it held (a count, never the values).

## Invariants this keeps

Every move is legal (LLM answers checked against the full legal set; AI fallback to `rank_moves` unchanged). `LLM_MAX_RETRIES` capped at 3. A missing value stays null (no `completion_tokens_details` → `reasoning_tokens` NULL). The game never reads analysis tables. One gunicorn worker (`backend/Dockerfile` `-w 1`). `schema.sql` only adds and is safe to re-run. The test suite only touches the throwaway database. AI chat line, `HEARD`/`CHAT`/`CHAT_SUMMARY`, `ai_mood`: untouched. Plus the rewritten and new invariants in Design 4.

## Gates

All backend pytest, fast tier (no database), in `backend/tests/`, except R4. They need no `git`, no YAML library and no network.

Text rules for G3, G4, G5 and G7: lines whose first non-blank character is `#` are dropped first, before any slicing or counting (a column-0 comment would otherwise end a slice). A "published port" is any quoted string matching `"(?:[\d.]+:)?\d+:\d+"`, so block lists and the dev file's `!override [..]` flow list are found the same way. A compose file is split by slicing from `^services:$` to the next line matching `^\S`, then splitting that slice at `^  (\w+):$`; top-level `networks:` and `volumes:` are read as their own slices. G6 is the exception: it counts over raw text, comments and Markdown headings included, because stale names sit mostly in `#` lines. So the compose header comments avoid G6's words too.

- **G1** `test_llm_provider.py`: imports `llm` in a fresh process (pattern of the old `test_groq_key_file.py`; prints booleans only). Env empty (no `LLM_*`, no `OPENAI_API_KEY`): exit 0; `LLM_BASE_URL == "http://127.0.0.1:8080/v1"` and the client's base URL equals it modulo one trailing slash; `LLM_MODEL == "qwen4-35b-a3b"`; `LLM_REASONING_EFFORT == "off"`; `_client.api_key == "not-needed"`; `LLM_MAX_TOKENS == 400`; client timeout `== 30`. Env `LLM_API_KEY=""`: `_client.api_key == "not-needed"`. Env `LLM_BASE_URL=http://llm:8080/v1`, `LLM_API_KEY=K_SENTINEL`: client uses both. Env `LLM_REASONING_EFFORT=high`: the constant and `CallLog(...).call_record()["reasoning_effort"]` both `== "high"`. `hasattr` is False for all 3 of `GROQ_API_KEY`, `GROQ_BASE_URL`, `_read_groq_key`.
- **G2** `test_llm_provider.py`, fake client recording kwargs: one call each to `pick_move_with_llm` and `pick_ai_move_with_llm` (fake through `_client_override`) and `explain_move_with_llm` (fake through `monkeypatch.setattr(llm, "_client", fake)`, since it has no override), 3 calls total. Each: `extra_body == {"reasoning_effort": "off"}` exactly (1 key), `max_tokens == 400`, `model == "qwen4-35b-a3b"` (literals, not the module constants). Before the calls it sets `llm.LLM_MODEL`, `llm.LLM_MAX_TOKENS` and `llm.LLM_REASONING_EFFORT` to those literals with `monkeypatch.setattr`, so an exported `LLM_*` cannot fail it; G1 proves the defaults.
- **G3** `test_compose_files.py`, `compose.yaml`: services are exactly `[db, migrate, backend, frontend]`; each of the 4 has 1 `mem_limit:` and 1 `cpus:`; exactly 1 published port in the file, `"127.0.0.1:8090:80"`, under `frontend`; `db`, `migrate`, `backend` have 0 `ports:`; `db` has `image: postgres:16-alpine`, `pg_isready -h 127.0.0.1 -U phonetic -d phonetic_chess`, the `/data/clients/phonetic-chess/pg:/var/lib/postgresql/data` volume, both `backup.postgres` labels, `POSTGRES_PASSWORD: ${DB_PASSWORD:?`; `${DB_PASSWORD:?` appears exactly 3 times (db, `migrate` `PGPASSWORD`, backend `DATABASE_URL`); the file has 0 `phonetic:phonetic@`, 0 `POSTGRES_PASSWORD: phonetic`, 0 `PGPASSWORD: phonetic`; `backend` has `LLM_BASE_URL: http://llm:8080/v1`, `networks: [default, llm]`, inside its `depends_on:` the line `migrate:` followed by `condition: service_completed_successfully` before the next key at `migrate:`'s indent, `restart: unless-stopped`, 0 `command:`; the services slice has exactly 1 `networks:` line, and it is in `backend` (`db`, `migrate`, `frontend` have 0); `migrate` has `dockerfile: db.Dockerfile` (once in the file), exactly 1 `command:` line whose value holds `-h db`, `ON_ERROR_STOP=1`, `-1` (matched as its own word, `(?<!\S)-1(?!\S)`) and `-f /docker-entrypoint-initdb.d/01-schema.sql`, inside its `depends_on:` the line `db:` followed by `condition: service_healthy` the same way, 1 `tmpfs:` with `/var/lib/postgresql/data`, `restart: "no"`; `frontend` has `restart: true`, `restart: unless-stopped`; the top-level `networks:` slice has `external: true` under `llm:`; 0 `secrets:`.
- **G4** `test_compose_files.py`, `compose.dev.yaml`: has `"127.0.0.1:8091:80"`; backend has `LLM_BASE_URL: http://10.0.2.2:8080/v1` and `networks: !override [default]`; db volumes name `db_data`, and the top-level `volumes:` slice has `db_data:`; the file has the top-level line `networks: !reset {}`; 0 `/data/clients`, 0 `8090`, 0 `llm:8080`, 0 `external:`; every published port starts `"127.0.0.1:`. One test function asserts that none of `docker-compose.yml`, `docker-compose.prod.yml`, `compose.override.yaml`, `docker-compose.override.yml` exists, so it fails as a whole today.
- **G5** `test_ci_workflow.py` moved to the new spec: jobs `== ["test"]`; 0 `id-token`, 0 `${{`, 0 `DEPLOY_ENABLED`, 0 `ci-deploy`, 0 `printenv`, 0 `compose config`, 0 `compose logs`; 3 `uses:` lines (was 4), each pinned to 40 hex; header triggers and `contents: read` as today; the test job still runs the 6 Verify needles and the auto-port testdb line. Removed with the job they test: `test_only_deploy_can_ask_for_an_oidc_token`, `test_deploy_waits_for_tests_and_is_off_until_enabled`, `DEPLOY_IF`. `test_expressions_only_map_repo_variables_into_env` becomes "0 lines contain `${{`".
- **G6** `test_no_aws_no_groq.py` (raw text, no comment dropping): 0 files at `scripts/deploy.sh`, `scripts/ci-deploy.sh`, `backend/tests/test_deploy_script.py`, `backend/tests/test_ci_deploy_script.py`, `backend/tests/test_groq_key_file.py`. Case-insensitive count 0 of `groq`, `parameter store`, `caddy`, `duckdns`, `docker-compose`, `\bec2\b`, `\baws\b`, `\bssm\b` in: `backend/controller/`, `backend/controller_operations/`, `backend/queries/`, `backend/scripts/`, `backend/*.py`, every text file under `frontend/` except `node_modules/`, `dist/`, `package-lock.json`, `*.test.*` and `*.png`, `compose.yaml`, `compose.dev.yaml`, `.env.example`, `.github/workflows/ci.yml`, `README.md`, `docs/project.md`, `docs/architecture.md`, `docs/gotchas.md`.
- **G7** `test_secrets_stay_server_side.py`: the `frontend` block of `compose.yaml` has 0 `env_file`, 0 `DB_PASSWORD`, 0 `LLM_API_KEY`; non-test files under `frontend/src/` plus `frontend/index.html` have 0 of either name; in `llm.py`, exactly 2 lines contain `LLM_API_KEY` (its definition and the `OpenAI(` argument) and the exact string `api_key=LLM_API_KEY` appears once (holds however the call is wrapped); over `*.py` files under `backend/`, skipping `tests/`, `vendor/`, `.venv`, `__pycache__`, `.pytest_cache` and `.benchmark-results` (the Verify venv lives at `backend/.venv`), the full text of each `logger.` or `print(` call, from its start to the matching `)` by paren depth (so a call wrapped over several lines is read whole), contains 0 of `DATABASE_URL`, `LLM_API_KEY`, `DB_PASSWORD`, `api_key` (0 today; it guards later edits); `backend/.dockerignore` has a `.env` line; `.env.example`'s uncommented non-blank lines are exactly `["DB_PASSWORD="]`.

Regression checks (pass before and after):
- **R1** fast tier, no database: `CallLog.add_attempt(..., usage=U)` where `U` has `prompt_tokens=N`, `completion_tokens=M`, `completion_tokens_details=None`; `attempt_rows[0]` has `reasoning_tokens is None`, `prompt_tokens == N`, `completion_tokens == M`. (`test_llm_call_log.py:661` covers no `usage` at all, not this.)
- **R2** `backend/Dockerfile` contains `"-w", "1"` exactly once.
- **R3** `test_public_repo.py`, a guard for later commits, not a failing-first gate: the tree already passes it, so it is not counted in "G1-G7 seen failing first"; C3 on the diff is this goal's failing-first proof. It walks the repo with `os.walk` (no `git`), skipping any entry named `.git` (a file in a worktree), `.claude/worktrees` (other checkouts), `node_modules`, `.venv`, `dist`, `__pycache__`, `.pytest_cache`, the gitignored local files (`.env`, `BACKLOG.md`, `backend/.benchmark-results/`, `*.log`, `.claude/settings.local.json`: not in git, so CI and homeserver scan the same set) and `*.png` files. Files are read with `errors="ignore"`, so a new binary asset cannot crash it. Over every file, `plans/` included, except `*.svg` (path data looks like IP addresses), for the IPv4 check only: every IPv4 match (octets 0-255, bounded by `(?<![\d.])` and `(?![\d.])`) is in {`127.0.0.1`, `0.0.0.0`, `10.0.2.2`, `172.17.0.2`}. Over every file, `plans/` and `*.svg` included: 0 matches of each `PRIVACY_EXTRA_NEEDLES` entry (Design 6). Over every file, `*.svg` included, except `plans/` and itself: 0 `tailscale`, 0 `\.ts\.net\b`. Prints only counts. Runs after `handoff.md` is rewritten.
- **R4** integration tier, already exists: `test_llm_call_schema.py::test_applying_schema_sql_again_changes_nothing` runs `cur.execute(schema_sql)` twice with no parameters; each such call is one simple-query message, which Postgres runs as one implicit transaction (C4 confirms the psycopg path in installed source). It shows `-1` is safe for this file and must keep passing.

## Checks (not pytest; output goes in the PR body)

- **C1** As `dev`, with `docker compose version` pasted: `docker compose -f compose.yaml -f compose.dev.yaml config --format json` shows 1 published port (`127.0.0.1`, `8091`), no network with `external: true`, no `/data/clients` path. `docker compose -f compose.yaml config --format json` (scratch `DB_PASSWORD`) passes `deploy-app`'s port check script with no "Refusing", shows `llm` as external and the `db` bind source `/data/clients/phonetic-chess/pg`. The PR gets only these extracted facts, never the full config (it holds the scratch password). The PR says these three apps-only parts are first exercised by the first apps deploy (admin step 7).
- **C2** Dev run, after Verify, before the PR. Start from an empty dev volume: paste `docker volume ls --filter label=com.docker.compose.project=phonetic-chess-dev` first, then `docker compose -f compose.yaml -f compose.dev.yaml down -v` only if every listed volume came from this branch's own earlier dev run (none on the first run); any other volume → stop and ask. Never the old `db_data` volume or any other project's. Then `up -d --build` on 8091 with the backend on `http://10.0.2.2:8080/v1`. Paste both `ps` and `ps -a`: `migrate` shows only in `ps -a`, Exited (0); 5 tables exist. Through `http://127.0.0.1:8091/api` (curl or browser), a single-player game: at least 1 human move and 1 AI move. From dev's own db: the AI ply's `llm_calls` row has `outcome = 'ok'` and `chosen_uci` equal to `moves.uci`; python-chess on `pre_move_fen` lists that uci as legal (True); `ai_line` or `tone_summary` non-NULL (a fallback leaves them NULL). A second `up -d` re-runs `migrate` (new exit time, code 0). Recreating the backend restarts the frontend, and `GET /api/sessions/nope` then answers 404, not 502. Then `down`.
- **C3** Privacy grep over added lines, excluding `plans/` and `backend/tests/test_public_repo.py` (both hold the pattern words themselves; R3 covers them): `git diff main...HEAD -- . ':(exclude)plans' ':(exclude)backend/tests/test_public_repo.py' | grep -E '^\+' | grep -nEi` with the IPv4, `tailscale`, `\.ts\.net`, `gsk_`, `sk-[A-Za-z0-9]{16,}` and `(api[_-]?key|password|token)\s*[:=]\s*[A-Za-z0-9_-]{12,}` patterns, plus one alternation built at run time from `PRIVACY_EXTRA_NEEDLES`. Each pattern is run on its own and its hit count pasted. Expected: 0 hits per pattern, except allowed IPs and hits the PR body lists one by one and explains (for example a test sentinel such as `K_SENTINEL` matching the key pattern). The extra-needle pattern must show 0, with no exceptions. The PR shows the count of extra needles, never the values.
- **C4** SDK and psycopg source facts in Design 3 and R4, read in the Docker venv; file and line in the PR.

## Assumptions

- A1 8091 is free on dev's loopback; the build checks with `ss -ltn` and picks the next free port above 8090 if not.
- A2 Health URL is `http://127.0.0.1:8090/` (nginx answers 200). deploy-watch needs a 2xx and no backend route answers 2xx without side effects, so this checks nginx only.
- A3 `DB_PASSWORD` is URL-safe (hex), since it goes into `DATABASE_URL`.
- A4 `apps`, `/home/apps/stacks/...`, `/data/clients/...`, `/etc/homeserver-pipeline/projects.conf`, `deploy-app`, `deploy-watch` stay in README: needed for the steps, and not a way to reach the box. The PR body repeats this.
- A5 `LLM_REASONING_EFFORT=off` is the default; `high` turns thinking on.
- A6 New error text: "The AI is unavailable right now, please try again in a moment".
- A7 Production data on EC2 is not moved (user decision).
- A8 With no public host, the absolute Open Graph and Twitter image/URL tags are removed, not repointed. Link previews lose their image.
- A9 Whether apps' Docker is rootless was not checked (dev cannot see it). An `apps`-owned data dir works either way.
- A10 `backend` keeps `env_file: .env` as the template does; G7 keeps secret names out of the frontend.
- A11 The bare word `homeserver` (branch name, plan, docs) is a role name, not an address; it stays allowed. Any full host name, domain or private-network name is not.
- A12 `backend` joins the shared external `llm` Docker network, as the user's brief (done-criterion 1: the backend joins `llm` and calls `http://llm:8080/v1`) and `~/templates/client-compose.yaml` prescribe. It is a bridge on the same host, not a door off the machine, and no host port goes beyond `127.0.0.1`. But the backend API has no auth, so any other container on `llm` (other client stacks, the LLM container) can reach `backend:5001`. Narrowed as far as is cheap: only `backend` joins (G3), so `db` and nginx stay off `llm`. Nothing in the stack can narrow it further, since the LLM is reachable only through that network. The PR body names this plainly, as an assumption the user can object to.

## Out of scope (to `BACKLOG.md`, which is gitignored, so also listed in `handoff.md` and the PR body)

- A backend health route that checks the database, for a deeper deploy-watch check.
- Moving `plans/` history off Groq names; `.claude/` agent settings that mention Groq hosts.
- Rate limiting and open CORS (unchanged).
- `claude-haiku` (shelved; branch untouched).
- `frontend/public/og-image.png` still shows the old host in its pixels; re-render from the edited SVG or delete it.

## Open questions

None open. No dependency change, no host port beyond `127.0.0.1` (the `llm` network join is A12, named in the PR body), no data migrated or deleted.

- Q1 (privacy): closed by the main session, 2026-12-25. The split-name example in `## Review round 1`, invariants #1, is replaced with placeholders, and the work moved to a fresh branch so no commit with the name is pushed.

## Review round 1

_Merged by the main session from three lens files. The admin user name and the SSH alias are written as `<admin user>` and `<ssh alias>`: the repo is public (invariants #1)._

### invariants

1. **high.** Plan, Gates R3, Checks C3, Design 4 new invariant 2. The plan breaks its own public-repo invariant. R3 lists `<admin user>` (the admin user) and `<ssh alias>` (the SSH alias, per `/home/dev/SERVER.md`) as literals, and `plans/homeserver-qwen.md` is already committed (875de8e). The R3 test file will hold the same literals. They are in git, and the branch gets pushed. C3 greps all added diff lines, so it matches the plan, this review and the R3 test file. It can never come out clean. Fix: R3 builds each needle from fragments at run time (for example `"<first half>" + "<second half>"`; the literal pieces were removed by the main session, repo is public). Describe the needles in the plan in words, not literals, and rewrite the committed plan lines. Run C3 with `-- . ':(exclude)plans'`, and exclude the gate file or fragment its needles.

2. **medium.** Design 1 `db` healthcheck ("as today") plus Design 2 `migrate`. `pg_isready -U phonetic -d phonetic_chess` has no `-h`, so it uses the unix socket (`docker-compose.yml:23`). During first-run init, the postgres entrypoint's temporary server listens on the socket only. The check can pass before TCP is up. `migrate` then runs `psql -h db` and fails. `ON_ERROR_STOP` makes it exit non-zero, `service_completed_successfully` is never met, and the first deploy on the empty `/data/clients/phonetic-chess/pg` fails. Fix: the `db` healthcheck uses `pg_isready -h 127.0.0.1 -U phonetic -d phonetic_chess`. Add that string to G3.

3. **medium.** Design 5 step 3. `sudo mkdir -p /data/clients/phonetic-chess/pg` creates a root-owned directory. The stack runs as `apps` through `deploy-app` (`/usr/local/sbin/deploy-app`, `as_apps docker compose up`). If apps' Docker is rootless (as dev's is), the postgres container cannot write a host-root-owned bind mount, and init fails with "permission denied". Fix: say `sudo install -d -o apps -g apps` (or `chown` after). Also state that `/data/clients/phonetic-chess` must exist and be writable by `apps`.

4. **medium.** Design 4 Docs list and G6 scope. `frontend/index.html` (lines 15, 21, 34) and `frontend/public/og-image.svg:60` name the retired `phoneticchess.duckdns.org` host. G6 scans only `frontend/src/` non-test files. Neither file is in the plan. The shutdown leaves dead og:url and og:image links, and G6 passes with `duckdns` still in the tree. The plan cannot name a replacement URL: the repo is public and no new public host is decided. Fix: remove the absolute `og:url`, `og:image` and `twitter:image` tags and the hostname text in the SVG, or make them relative. Add `frontend/index.html` and `frontend/public/` to G6. Log it as an assumption.

5. **medium.** G3, service split at `^  (\w+):$`. Run over the whole file, this also matches `  llm:` under top-level `networks:` (and `  db_data:` in `compose.dev.yaml`). "Services are exactly `[db, migrate, backend, frontend]`" fails by construction. The gate would fail for the wrong reason and could not go green without a relaxation. Fix: slice the text from `^services:$` to the next line matching `^\S`, then split. Say so in G3.

6. **medium.** Invariant "`migrate` applies `schema.sql` before the backend starts, on every deploy" has no behavioural gate. G3 only checks strings (shape, not invariant: AGENTS "Assert the invariant, not the shape"). C2 is manual and unfrozen. Also, `psql -f` without `-1` runs `schema.sql` outside a transaction. `backend/schema.sql` lines 45-46 and 105-106 are `DROP CONSTRAINT` then `ADD CONSTRAINT`, so an error between them (now every deploy, not once) leaves a live table without its CHECK. Fix: add `-1` to the `migrate` command and to G3. Add an integration-tier test: apply `schema.sql` twice with `psql -1` to the throwaway DB, assert exit 0 and the same table set.

7. **low.** Design 1 omits `restart:` for `backend` and `frontend`. The template sets `restart: unless-stopped`. After a host reboot, only `db` returns. Fix: add `restart: unless-stopped` to both. Keep `restart: "no"` on `migrate`. Assert it in G3.

8. **low.** New invariant 1, "DB password comes only from `.env`". G3 checks `POSTGRES_PASSWORD: ${DB_PASSWORD:?` and 0 `phonetic:phonetic@`. It does not check that `migrate`'s `PGPASSWORD` and `backend`'s `DATABASE_URL` use `${DB_PASSWORD:?`. Fix: add both to G3, plus 0 `PGPASSWORD: phonetic`.

9. **low.** New invariant "Dev first" has no gate. It is a process rule, and C2 (manual) is its only check. Fix: say in the invariant that the PR body (C2 output) is the check, so it is not read as gated.

10. **low.** New invariant 1 says `db` data lives under `/data/clients/phonetic-chess/`, but `compose.dev.yaml` uses a named volume. Fix: scope the invariant to `compose.yaml` in words, as G3 does.

12. **medium.** Design 4 invariant rewrite 3 (CI/deploy). The old invariant also says the deploy "never reads, prints or changes `backend/.env`", "never prints environment, compose config or container logs", and "at most one deploy runs on the box at a time". The replacement keeps none and does not list them as dropped. Changing or removing an invariant is Stop-and-ask, and only the listed rewrites are approved. Fix: list each dropped clause in the rewrite list with its reason (deploy script gone; deploy-watch's `flock` serialises deploys), or keep "never printed" for `DB_PASSWORD` and `LLM_API_KEY`. (From scope #3.)

13. **medium.** Design 1 `backend`, `env_file: .env`, against the rewritten secrets invariant. The whole stack `.env` (incl. `DB_PASSWORD` and any future key) goes into the backend environment, and no gate keeps `LLM_API_KEY` and `DB_PASSWORD` out of the frontend, bundle or logs. Fix: pass only `LLM_*` and `DB_PASSWORD` through `environment:` and drop `env_file`, or add one fast-tier test: the `frontend:` block has 0 `env_file`, 0 `DB_PASSWORD`, 0 `LLM_API_KEY`; non-test `frontend/src` has 0 of both. (From scope #4 and gates #5.)

14. **low.** G3 and G4 count raw text, comments included. The planned header comment and the dev file's "collides with apps' 8090" rationale would trip G4's 0 `8090`. Fix: every text gate drops lines whose first non-blank character is `#` before counting. (From gates #3.)

15. **low.** G3 password rule (extends 8). Assert `${DB_PASSWORD:?` exactly 3 times (db, `migrate` `PGPASSWORD`, backend `DATABASE_URL`), and that `migrate` has `dockerfile: db.Dockerfile`. (From gates #6.)

16. **low.** Dev-override invariants (published port only on 127.0.0.1, no `external:`) have no gate beyond two strings. Fix: G4 also asserts 0 `external:`, `networks: !override [default]` under backend, and `db_data` in db volumes. (From gates #4, scope #7.)

17. **low.** G6 patterns miss `docker-compose` and the paths `backend/scripts/`, `backend/tests/stub_bin.py`. Stale names remain (`.env.example:6`, `docs/architecture.md:45,483`, `llm.py:11`, `testdb.sh` header). Fix: add them. (From scope #5.)

SAME AS gates #1 = my 5. SAME AS gates #2 = my 4. SAME AS scope #1 = my 2. SAME AS scope #2 (first half, directory ownership) = my 3. SAME AS gates #7 = my 1 in part (C3 matches the new test file's literals).

DISPUTE gates #7: "R3 skips `plans/`". The committed plan already holds `<admin user>` and `<ssh alias>`, so skipping `plans/` hides a real leak. Fix the plan text (my 1) and let R3 scan `plans/` too.

DISPUTE scope "Checked, no finding: Public repo": the plan's R3 text puts the admin user and SSH alias in git, in a file already committed (my 1).

11. **low.** A4 puts `apps`, `/home/apps/stacks/...` and `/etc/homeserver-pipeline/projects.conf` in the public README. The new invariant forbids "an SSH alias or user". A4 decides this alone. Fix: keep it, but log it as an assumption in the PR body. R3 should also scan `frontend/index.html`, `frontend/public/` and `BACKLOG.md`.

### gates

1. HIGH. G3, "split into services at `^  (\w+):$`". The top-level `networks:` block puts `  llm:` at two spaces, so the splitter reads it as a fifth service. "Services are exactly [db, migrate, backend, frontend]" cannot pass on a correct compose.yaml. The same happens in compose.dev.yaml with `  db_data:`. The builder will be tempted to loosen the assert. Fix: say in the plan that the split covers only the lines between `services:` and the next column-0 key, and that `networks:` and `volumes:` are read separately.

2. MEDIUM. G6 scope vs Goal 4 and the privacy invariant. G6 scans only non-test files under `frontend/src/`. `frontend/index.html` (3 hits: og:url, og:image, twitter:image) and `frontend/public/og-image.svg` (1 hit) name `phoneticchess.duckdns.org`, the retired AWS host. Design 4 does not list them either, so the work is missing and so is its gate. Fix: add both files to Design 4 (drop or neutralise the absolute URLs). Widen G6 to all of `frontend/` except `node_modules`, `package-lock.json` and `*.test.*`.

3. MEDIUM. G3 and G4 count raw text, comments included. The plan puts a header comment in compose.yaml. The plan's own dev-file rationale says "never collides with apps' 8090", which would trip G4's "0 `8090`". A comment such as "no ports:" or "no secrets:" would trip G3's 0-counts. ci.yml's header carries the same risk for G5's `id-token`, `DEPLOY_ENABLED` and `ci-deploy` counts. Fix: state that every text gate drops lines whose first non-blank character is `#` before counting. Also say how "published port" lines are found. They need a rule that works for block lists and for the `!override [..]` flow list in the dev file.

4. MEDIUM. Dev override semantics have no pytest gate. G4 checks only two strings and four absences. Nothing asserts `backend.networks: !override [default]`, that the `llm` external network is removed, that `db_data` replaces the `/data/clients` bind, or that `LLM_BASE_URL` is `10.0.2.2` under backend. C1 checks this, but by hand, so CI never sees it. Fix: add to G4: 0 `external:`; `networks: !override [default]` under backend; `db_data:` in db volumes and in top-level `volumes:`; `LLM_BASE_URL: http://10.0.2.2:8080/v1` under backend. Keep C1 as the real-Compose proof.

5. MEDIUM. No gate for the rewritten secrets invariant. `LLM_API_KEY` and `DB_PASSWORD` replace `GROQ_API_KEY`, but nothing asserts they stay out of the frontend and the logs. The backend gets the whole stack `.env` through `env_file`. Fix, one fast-tier test: the `frontend:` block of compose.yaml has 0 `env_file`, 0 `DB_PASSWORD`, 0 `LLM_API_KEY`; `frontend/src` (non-test) has 0 `LLM_API_KEY` and 0 `DB_PASSWORD`; no logger line in `llm.py` interpolates `_client.api_key` or `LLM_API_KEY`. If the last is out of scope, drop it and say so.

6. MEDIUM. G3 is thin on `migrate` and on the password rule. It does not assert `migrate`'s `build` (context `./backend`, dockerfile `db.Dockerfile`). Without that, `migrate` could use the plain image, which has no schema file, and G3 would still pass. It asserts `${DB_PASSWORD:?` only for `POSTGRES_PASSWORD`. Fix: assert `dockerfile: db.Dockerfile` appears once, under `migrate`, and `${DB_PASSWORD:?` appears exactly 3 times (db, migrate `PGPASSWORD`, backend `DATABASE_URL`). Add an assert on `.env.example`: one uncommented `DB_PASSWORD=` line with an empty value, and 0 uncommented lines of the form `KEY=value` that look like a real secret. G6 only checks that file for `groq`.

7. MEDIUM. R3 is narrower than the invariant it guards. The invariant says "Git never holds" an IP, hostname or SSH alias. R3 scans a fixed file list plus `handoff.md`, and misses `.claude/`, `backend/tests/`, `plans/`, `frontend/index.html`. C3 covers added lines only, and will itself match the literals in the new test files (`tailscale`, `<admin user>`), which contradicts "only the 3 allowed IPs may appear". Fix: R3 walks the repo with `os.walk`, skipping `.git`, `node_modules`, `.venv`, `plans/` and its own file. Do not shell out to `git`: python:3.12-slim has none. Run it after `handoff.md` is rewritten. Tell C3 to exclude the new test file.

8. MEDIUM. R1 is described as an `llm_call_attempts` row, which needs the database, but the plan says all gates are fast tier. The existing test at `test_llm_call_log.py:661` covers `usage=False` (no usage at all), not usage with `completion_tokens_details=None`, so R1 is new. Fix: write R1 against `CallLog.add_attempt` and `attempt_rows[0]`, no database. Assert `reasoning_tokens is None`, `prompt_tokens == N`, `completion_tokens == M` from the fake.

9. LOW. G1 asserts `_client.api_key` "non-empty". That is the shape, not the value. Fix: `== "not-needed"`. Add a case with `LLM_API_KEY=""` that also gives `"not-needed"` (the `or` branch). Add a case with `LLM_REASONING_EFFORT=high` where the constant and `CallLog.call_record()["reasoning_effort"]` both equal `"high"`, since the plan says the column keeps recording it.

10. LOW. G2 `model == llm.LLM_MODEL` compares a value with itself and passes today. Fix: compare with the literal `"qwen4-35b-a3b"`. State how `explain_move_with_llm` gets its fake: it has no client override, so the test must `monkeypatch.setattr(llm, "_client", fake)`. "(3 calls)" is unclear; say "one call each, 3 total".

11. LOW. G4 absence of `compose.override.yaml` and `docker-compose.override.yml` already passes today. If parametrised they become gates that pass before the work. Fix: keep all four absences in one test function, so it fails as a whole today (`docker-compose.yml` and `docker-compose.prod.yml` exist).

12. LOW. G5. Existing `test_expressions_only_map_repo_variables_into_env` (test_ci_workflow.py:95-100) asserts the expression list is non-empty. After the deploy job goes there are 0 expressions, so it fails for the wrong reason. The plan's "old deploy asserts are removed" does not name it. Fix: say it flips to "0 `${{`", and the `== 4` `uses:` count (line 82) becomes 3.

13. LOW. R2 only checks the Dockerfile. Nothing stops `compose.yaml` from adding a `command:` on `backend` that changes the worker count. Fix: add "backend block has 0 `command:`" to G3.

14. LOW. Run-anywhere. The gates read the whole repo (`REPO_ROOT` is `parents[2]` of `tests/stub_bin.py`). The Docker recipe must mount the repo root, not `backend/`, or G3-G6 and R3 fail with "missing file". No gate needs `git`, a YAML library or the network, so they can run in python:3.12-slim and on the Actions runner. Fix: say "repo root mounted" in Design 6.

15. LOW. C2 and the apps path. The dev override swaps the three things that make the apps stack different (the `llm` network, the `/data/clients` bind mount, the `http://llm:8080/v1` URL). Dev never runs them, so the first real exercise is after merge, by deploy-watch. Fix: C1 also checks `docker compose -f compose.yaml config --format json` shows `llm` as external and the `db` bind path; the PR body says the first apps deploy is the proof for these three.

#### Cross-check additions

16. HIGH (from invariants #1). R3 and C3 are self-defeating. R3's test file holds the literals `<admin user>` and `<ssh alias>`, and `plans/homeserver-qwen.md` already holds them in git. C3 greps all added lines, so it can never come out clean, and the public-repo invariant is broken by its own gate. This also sharpens my #7. Fix: build the needles from fragments at run time, describe them in words in the plan, and exclude `plans/` from C3.

17. MEDIUM (from invariants #2, scope #1). G3 pins the healthcheck "as today", but `pg_isready -U phonetic -d phonetic_chess` has no `-h`, so on a first start it checks the unix socket, not TCP. `migrate` uses `psql -h db`. On an empty data dir the first deploy can fail. No gate or check covers a fresh volume. Fix: G3 asserts `pg_isready -h 127.0.0.1` in the `db` block. Add a C2 step that starts from `down -v`.

18. MEDIUM (from invariants #6). The migrate invariant is asserted by string only, and `psql -f` without `-1` is not atomic. `schema.sql` has DROP CONSTRAINT then ADD CONSTRAINT pairs, so a failure between them leaves a table without its CHECK on every deploy. Fix: G3 asserts `-1` in the `migrate` command. Add one integration test that applies `schema.sql` twice with `psql -1` to the throwaway DB, asserting exit 0 and an identical table set (5 tables plus the `llm_call_metrics` view).

19. LOW (from invariants #7, #8). G3 does not assert `restart: unless-stopped` on `backend` and `frontend`, or `PGPASSWORD`/`DATABASE_URL` using `${DB_PASSWORD:?`. The second is already in my #6; add `restart` and 0 `PGPASSWORD: phonetic`.

20. LOW (from scope #5). G6 does not match `docker-compose` and does not scan `backend/scripts/` or `backend/tests/stub_bin.py`. `.env.example:6`, `docs/architecture.md:45,483` and `testdb.sh` name the old compose files. Fix: add `docker-compose` to G6 patterns, and scan `backend/scripts/`. Do not scan `stub_bin.py` for `aws`; its docstring is already in Design 4.

21. LOW (from scope #4). If the builder drops `env_file` as scope #4 suggests, my #5 still stands. G3 should then assert 0 `env_file` in `backend` and that `environment:` carries only the named keys.

SAME AS invariants #5: my #1 (service split). SAME AS invariants #4: my #2 (duckdns files in `frontend/`). SAME AS scope #2 / invariants #3: my #15 (apps path unexercised) and its fix, plus a `chown` of the data dir. SAME AS invariants #11: my #7 (R3 scan list should add `frontend/index.html`, `frontend/public/`, `BACKLOG.md`).

DISPUTE scope #8: `10.0.2.2:55432` reaching a host-loopback port from a dev container is the documented path (`/home/dev/SERVER.md` uses the same address for the LLM bound on 127.0.0.1:8080). It is not an unstated assumption. The Node pin is fair.

### scope

(Written by the main session from the scope grader's report: the grader had no file-create tool.)

0 high, 3 medium, 5 low.

#### Medium

1. **`migrate` can fail on a fresh data directory.** Design 2 runs psql over TCP (`-h db`) once `db` is `service_healthy`; the healthcheck is today's `pg_isready -U phonetic -d phonetic_chess`, over the unix socket (`docker-compose.yml:22-26`). On first start of an empty data dir the entrypoint runs a temporary socket-only server, so `pg_isready` can pass before TCP is up; `migrate` exits non-zero, `backend` never starts, the first deploy fails. Not covered by G3/C1/C2 (C2 may run on a volume that already has data). Fix: TCP healthcheck (`pg_isready -h 127.0.0.1 -U phonetic -d phonetic_chess`) or a retry loop in `migrate`; add a C2 step from a wiped dev volume (`down -v` first); G3 asserts the healthcheck line.
2. **The `apps` stack is never exercised before merge, and admin step 3 is probably wrong.** Step 3 says `sudo mkdir -p /data/clients/phonetic-chess/pg`. `apps` runs rootless Docker; `postgres:16-alpine` runs as uid 70, mapped to a sub-uid; a root-made dir is not writable by it. The template uses `postgres:17` (Debian, uid 999) and does not say how the dir is made. The bind mount, the external `llm` network, `http://llm:8080/v1` and the postgres uid are first exercised after merge. Fix: make the dir as `apps` or let Docker create it, say what to check; or use the Debian image like the template. Add a first-deploy checklist (README and `handoff.md`): `docker compose ps`, curl to 8090, one AI move. Say in the PR that C1/C2 cannot cover the apps path.
3. **Invariant rewrites silently drop clauses.** The old CI/deploy invariant also says "never reads, prints or changes `backend/.env`", "never prints environment, compose config or container logs", "at most one deploy runs at a time". The Design 4 replacement keeps none. Fix: list these removals in the rewrite list with the reason (deploy script gone; deploy-watch's `flock` serialises deploys), or keep "never printed" for `DB_PASSWORD` and `LLM_API_KEY`.

#### Low

4. **Root `.env` goes into the backend container in full.** `env_file: .env` injects `DB_PASSWORD` and any future keys. Fix: use `environment:` entries only (`LLM_API_KEY: ${LLM_API_KEY:-}` etc.) and drop `env_file`. (The backend build context is `./backend`, so `.env` is not in the image.)
5. **Stale references not all gated.** `.env.example:6` names `docker-compose.yml`; `docs/architecture.md:45`, `:483` name `docker-compose.yml`/`docker-compose.prod.yml`; `llm.py:11` Parameter Store comment; `testdb.sh` header says "compose stack"; `ci.yml:1-2,58` AWS header and comments. G6 does not scan for `docker-compose` and does not include `backend/scripts/`. Fix: add `docker-compose` to G6's patterns; add `backend/scripts/` and `backend/tests/stub_bin.py` to its scan.
6. **Health URL checks nginx only (A2).** `http://127.0.0.1:8090/` returns 200 with `backend` down; deploy-watch only logs. Fix: keep it, state the limit in README and `handoff.md`.
7. **The dev override leaves things unproven.** Design 1 hedges on the `!reset`/`!override` form for the top-level `llm` network, and assumes `depends_on ... restart: true` with `service_completed_successfully` runs under rootless Compose 2.40.3. Fix: C1's `config --format json` is the proof; paste `docker compose version` in the PR; G4 asserts `compose.dev.yaml` has no top-level `external:` line.
8. **Verify in a container carries unstated assumptions.** Design 6 reaches the test db at `10.0.2.2:55432`; testdb publishes on `127.0.0.1:55432`. Fix: check or document that this is reachable; else use `--network host` (or share the db container's network). Pin node to CI's version.

#### Cross-check (after reading the invariants and gates files)

- SAME AS invariants #2: finding 1 (healthcheck over the unix socket, `migrate` over TCP).
- SAME AS invariants #3: finding 2 (root-owned `mkdir` under rootless `apps` Docker).
- SAME AS gates #15: finding 2 (apps path never exercised before merge).
- SAME AS gates #14 / mine 8: the container recipe must mount the repo root; add to finding 8.
- Missed by scope, seen by others, confirmed: `frontend/index.html` (lines 15, 21, 34) and `frontend/public/og-image.svg:60` still name the retired duckdns host (invariants #4, gates #2). Medium. Not in Design 4 and not in G6's scan, so the "no AWS/Caddy/duckdns" Goal is not met. Fix as they say: drop or make relative the og:url, og:image, twitter:image tags and the SVG text; widen G6 to `frontend/` minus `node_modules`, lockfile, tests.
- Missed by scope, confirmed: `psql -f` without `-1` (invariants #6). Medium. `schema.sql` DROP then ADD CONSTRAINT would now run on every deploy and a mid-run error leaves a table without its CHECK. Fix: `-1` in `migrate`, assert it in G3.
- Missed by scope, confirmed: `backend` and `frontend` have no `restart: unless-stopped` (invariants #7). Low. After a host reboot only `db` returns. Fix: add it and assert in G3.
- Missed by scope, confirmed (high, invariants #1): R3 and C3 name the admin user and the SSH alias as literals, and `plans/homeserver-qwen.md` (committed in 875de8e) already holds them in a public repo. This breaks Goal 7 / the plan's own public-repo invariant. Fix: build the needles from fragments in the test, describe them in words in the plan, rewrite the committed plan lines, exclude `plans/` from C3.
- Overlap with finding 4: gates #5 (secrets gate) asks for tests that `DB_PASSWORD` / `LLM_API_KEY` stay out of the frontend block. Same fix path: prefer `environment:` entries on `backend` and no `env_file`.
- DISPUTE invariants #11: A4 is already logged in the plan's Assumptions list, so it is not an unlogged decision. Keep only the note that the PR body repeats it. Severity should be dropped, not raised.
- DISPUTE gates #7: "R3 walks the repo, skipping `plans/`" conflicts with invariants #1, which says the committed plan holds the literals. Skipping `plans/` hides that; the plan lines must be rewritten, not only skipped.
- DISPUTE gates #3 (partly): stripping `#` comment lines is right, but the dev-file example is wrong as written: G4's "0 `8090`" is a risk only if the dev header comment says it; the simpler fix is to keep that comment free of the number. Either fix is fine.

#### Checked, no finding

- Stop-and-ask: no dependency change, every published port on 127.0.0.1, no data migrated or deleted, rewrites recorded as approved.
- Public repo: no host IP, hostname, SSH alias or key planned; README uses `<your-ssh-alias>`; allowed IPs 127.0.0.1, 0.0.0.0, 10.0.2.2; A4 keeps `apps` and `/home/apps/stacks`.
- Rename: references in tests and scripts are in files the plan deletes; docs covered by the rewrite list (see 5).
- `compose.yaml` against `deploy-app`: port check passes; has `name:`, limits, labels.
- nginx and frontend build args need no change. `GameView.jsx:274` covered.

## Decisions round 1

### invariants

1. **Applied another way.** Needles come from the env var `PRIVACY_EXTRA_NEEDLES`, not fragments: a split name is still the name in git (Design 6). The plan body already uses placeholders. C3 excludes `plans/` and R3's file; R3 scans `plans/` for IPs and the env needles. The review's own fragment example is Open question Q1.
2. **Applied.** `db` healthcheck `pg_isready -h 127.0.0.1 ...`, asserted in G3; C2 starts from an emptied dev volume.
3. **Applied.** Admin step 3 is `sudo install -d -o apps -g apps` for both dirs; A9 says apps' Docker mode was not checked.
4. **Applied.** Verified `frontend/index.html:15,21,34` and `og-image.svg:60`. The six image/URL tags are removed, the SVG line deleted, G6 scans `frontend/`; A8; `og-image.png` (host baked into pixels, checked) to BACKLOG.
5. **Applied.** G3/G4 slice `services:` to the next column-0 key (text rules above G1).
6. **Applied another way.** `-1` added to `migrate` and asserted in G3. The asked-for test already exists: `test_llm_call_schema.py:248` applies `schema.sql` twice and passes today, so it is R4, not a gate. The test image has no `psql` anyway. `migrate` itself is proven by C2.
7. **Applied.** `restart: unless-stopped` on `backend` and `frontend`, in G3.
8. **Applied.** G3: `${DB_PASSWORD:?` exactly 3 times, 0 `PGPASSWORD: phonetic`.
9. **Applied.** "Dev first" says its check is the C2 output in the PR body.
10. **Applied.** Invariant scoped to `compose.yaml` in words.
11. **Applied.** A4 was already logged; it now names `projects.conf` and says the PR repeats it. R3 walks the whole repo, so `frontend/index.html`, `frontend/public/` and `BACKLOG.md` are covered. The invariant now names "the admin account's user name", not any user, since `apps` must appear.
12. **Applied.** Each dropped clause is listed with its reason. This stays inside the user-approved rewrite of an invariant that names Parameter Store. Verified `/usr/local/sbin/deploy-app:27-48` (config piped to the port check, only `compose ps` printed) and `deploy-watch:64` (`flock`).
13. **Applied another way.** `env_file` stays. Listing keys as `${LLM_X:-}` would pass empty strings, and `llm.py` does `int(os.environ.get("LLM_TIMEOUT", "30"))`, which fails on `""`. G7 keeps both secret names out of the frontend block, `frontend/src` and `index.html`, and limits `api_key` in `llm.py` to the constructor (A10).
14. **Applied.** Comment lines are dropped before counting, and compose comments never name a port.
15. **Applied.** In G3: 3 × `${DB_PASSWORD:?`, `dockerfile: db.Dockerfile` once, under `migrate`.
16. **Applied.** G4: 0 `external:`, `networks: !override [default]` and the 10.0.2.2 URL under backend, `db_data` in db volumes and in top-level `volumes:`.
17. **Applied.** G6 adds the `docker-compose` pattern and `backend/scripts/`. `stub_bin.py` is not scanned: its docstring fix is already in Design 4 (gates #20 agrees).
- DISPUTE gates #7 (skip `plans/`): **upheld.** R3 scans `plans/` for IPs and the env needles. Word needles skip `plans/` because plans name those words on purpose.
- DISPUTE scope "Public repo, no finding": **upheld**, see 1.

### gates

1. SAME AS invariants 5.
2. SAME AS invariants 4.
3. **Applied.** Comment rule, plus one published-port rule (a quoted `"(?:[\d.]+:)?\d+:\d+"`) that works for block and flow lists. Scope's partial DISPUTE: both fixes taken.
4. **Applied.** See invariants 16.
5. **Applied another way.** G7. The logger part became line counts in `llm.py`: 2 lines with `LLM_API_KEY`, 1 with `api_key`.
6. **Applied.** `dockerfile: db.Dockerfile` once, 3 × `${DB_PASSWORD:?`. G7: `.env.example`'s uncommented non-blank lines are exactly `["DB_PASSWORD="]`.
7. **Applied another way.** R3 uses `os.walk` over the whole repo, `plans/` included (see the DISPUTE above), and C3 excludes the test file. Grep check: `frontend/public/icons.svg` path data matches the IPv4 regex, and `plans/ci-free-port.md:7` holds `172.17.0.2`. So R3 skips `*.svg` and allows that one bridge address. It also skips other checkouts, caches and gitignored `.env` files.
8. **Applied.** R1 is fast tier on `CallLog.add_attempt` / `attempt_rows[0]`. Verified `llm.py:97-117` and `test_llm_call_log.py:661` (no-usage case only).
9. **Applied.** `== "not-needed"`, plus an empty `LLM_API_KEY` case and a `high` case through `CallLog.call_record()`.
10. **Applied.** Literal model and effort. Verified `explain_move_with_llm` calls the module `_client` (`llm.py:496`), so the fake is monkeypatched. "One call each, 3 total".
11. **Applied.** All four absences in one test function.
12. **Applied.** Verified `test_ci_workflow.py:82` (`== 4`) and `:95-100`. The plan names the removed and flipped tests.
13. **Applied.** G3: backend has 0 `command:`.
14. **Applied.** Design 6 mounts the repo root at `/repo`.
15. **Applied.** C1 checks the apps config: `llm` external and the bind source. Admin step 7 is the first-deploy checklist, and the PR says so.
16. SAME AS invariants 1.
17. SAME AS invariants 2.
18. SAME AS invariants 6.
19. SAME AS invariants 7 and 8.
20. SAME AS invariants 17.
21. **Rejected.** Moot: `env_file` is kept (invariants 13). G7 covers the frontend side.
- DISPUTE scope #8 (`10.0.2.2:55432` is fine): **settled by measurement.** Neither form: Verify uses `--network container:pc-test-db` and `127.0.0.1:5432`, already run on `main` (482 passed, 11 allowed skips).

### scope

1. SAME AS invariants 2. The `down -v` first step in C2 is applied, limited to project `phonetic-chess-dev`, whose volume is this feature's throwaway.
2. **Applied.** Dir ownership (invariants 3), first-deploy checklist and PR note (gates 15). Not switched to the Debian image: `postgres:16-alpine` matches `db.Dockerfile`/testdb, and an `apps`-owned dir works for either uid.
3. SAME AS invariants 12.
4. SAME AS invariants 13.
5. SAME AS invariants 17.
6. **Applied.** README and `handoff.md` say the health URL checks nginx only.
7. **Applied.** C1 pastes `docker compose version`, and G4 asserts 0 `external:`.
8. **Applied another way.** Uses the main session's measured container form (see the gates DISPUTE). `node:20-alpine` matches CI's node 20.
- DISPUTE invariants #11: **scope upheld.** A4 was already logged; no severity raise, only the PR repeat.
- DISPUTE gates #7: **upheld**, as under invariants.
- DISPUTE gates #3 (partly): both fixes taken (gates 3).

## Review round 2

_Merged by the main session from three lens files (changed parts only)._

### invariants

Round-1 invariants findings 1-17 checked in the plan body: all landed (healthcheck `-h`, `install -d -o apps`, `-1`, restart lines, 3 x `${DB_PASSWORD:?`, scoped invariants, dropped clauses listed, services slice rule, comment rule, G6/G7 scope, R3 env needles). Open items:

1. **medium.** Design 4, new invariant 2 against the plan's own text. The invariant says git never holds "a hostname ... for the box". The plan, branch name and `handoff.md` (7 hits today) use the bare word `homeserver`. R3 and C3 do not needle it, so the rule and the gate disagree. Fix: add to the invariant: "the bare word `homeserver` (a role name that does not resolve) is allowed; any FQDN, tailnet name, SSH alias or admin user name is not".

2. **medium.** Design 6 and R3: the admin-user and SSH-alias half of the public-repo invariant has no gate in CI. There `PRIVACY_EXTRA_NEEDLES` is unset, so R3 checks IPs and `tailscale` only, and a later PR can leak the names with CI green. Fix: state in the invariant that this half is checked only on the homeserver Verify and C3 runs, and put the same line in `handoff.md` and the PR body. Do not call it gated.

3. **low.** G3: `condition: service_completed_successfully` is asserted "in backend", not under `depends_on: migrate:`. A backend waiting on another service passes. Fix: assert the string sits inside the `migrate:` entry of backend's `depends_on`.

4. **low.** G7 and the secrets invariant: nothing keeps `LLM_API_KEY`, `DB_PASSWORD` or `DATABASE_URL` (holds the password; read at `backend/db.py:19`) out of log calls. Fix: add to G7 that no `logger.*` or `print(` line in non-test `backend/` contains `DATABASE_URL`, `LLM_API_KEY`, `DB_PASSWORD` or `api_key`; or say the rule is review-checked only.

5. **low.** G7 "exactly 1 line contains `api_key`" depends on how `OpenAI(...)` is wrapped (`llm.py:59` is its own line today, so it holds, but a re-format breaks it). Fix: word it as "the one `api_key=LLM_API_KEY` argument", and keep the count on that exact string.

6. **low.** Design 3 changes the `LLM_REASONING_EFFORT` default from `none` to `off`. `llm_calls.reasoning_effort` is `NOT NULL` text, no CHECK (`schema.sql:84`), so old rows say `none` and new rows `off`. No break, but not stated. Fix: one line in the PR body and `docs/architecture.md`: old rows keep `none`, no backfill (matches "never backfilled").

8. **medium.** (from gates #1) The invariant text in Design 4 contains the word `tailscale`, and R3 asserts 0 of it in every file except `plans/` and itself, `docs/project.md` included. Copying the invariant as written makes R3 fail on the PR's own docs. Fix: reword to "a private-network name for the box" in the invariant text. Also folds into my 1.

9. **low.** (from scope #6) R3 guards a new invariant but sits under "pass before and after". The tree today holds only allowed IPs, so R3 passes before the work exists; it is not a failing-first gate (AGENTS, Tests first). Fix: say in the plan that R3 is a guard for later commits and C3 is the failing-first proof; keep R3 out of the "seen failing first" count.

10. **low.** (from gates #4) R3 reading details can make the privacy gate fail or false-hit: non-UTF-8 files, `.git` as a file in a worktree, IPv4 regex without boundaries (`1.2.3.4.5` hits), `BACKLOG.md` gitignored so absent in CI. Fix: as gates #4.

SAME AS gates #5 = my 3 (backend `depends_on` must name `migrate:`).

DISPUTE scope #3 (severity): the old CI/deploy invariant names Parameter Store and AWS, and the user approved rewriting invariants that name them, so rewriting that whole invariant, with each dropped clause listed, is inside the approval. Keep it low. Fix still cheap: keep one sentence "No script or CI step in the repo prints environment, compose config, container logs or `.env`", which costs nothing and removes the doubt.

No overlap with gates #2, #3, #6, #7 or scope #1, #2, #4, #5, #7 on my lens; none of them breaks an invariant.

7. **low.** C2 `down -v` deletes data (Stop-and-ask: "deleting data"). The plan limits it to the new throwaway project `phonetic-chess-dev`. Fix: run and paste `docker volume ls` for that project first; run `down -v` only if the volume came from this feature's own earlier dev run.

### gates

Round-1 gates findings all landed in the plan body (healthcheck `-h`, `-1`, service slice, comment rule, G7, R1 fast tier, `/repo` mount, `restart:`, 3 x `${DB_PASSWORD:?`, `dockerfile: db.Dockerfile`, four-absence test, G5 flips, C1 apps-config check). Checked: G1, G2, G3, G4, G5, G6, G7 fail today for missing behavior (G1: `hasattr` on the 3 Groq names and the defaults; G2: `extra_body` today is `{"reasoning_effort": "none", "reasoning_format": "hidden"}`, `llm.py:327-330, 505-508`; G3/G4/G7: no `compose.yaml`, `.env.example` line is `GROQ_API_KEY=gsk_replace_me`; G5: jobs are `["test","deploy"]`, 4 `uses:`; G6: `docker-compose.yml`, `scripts/deploy.sh`, `test_groq_key_file.py` exist). R1-R4 pass today by design. None needs git, psql, a YAML library or the network; all read files via `REPO_ROOT` (`stub_bin.py`), which works at `/repo` and in Actions. Findings below.

1. **medium.** Design 4 "New invariants" bullet 2 versus R3. The invariant text to be written into `docs/project.md` says "a hostname or Tailscale name for the box". R3 asserts 0 matches of `tailscale` in every file except `plans/` and its own file, and `docs/project.md` is neither. If the builder copies the invariant as written (the plan's own wording), R3 fails on the PR's own docs, and the only way to green is to relax R3 or reword late, after the plan froze. Evidence: plan line 82 (the invariant) against line 134 (R3). Fix: reword the invariant in the plan to avoid the word ("a private-network name for the box"), or list `docs/project.md` as exempt from the word needles in R3. Prefer the reword; it keeps R3 simple.

2. **medium.** G3 `migrate` assertions versus Design 2. G3 matches `-1` as a bare word (`(?<!\S)-1(?!\S)`) and the substring `-f /docker-entrypoint-initdb.d/01-schema.sql`. Both hold only if `command:` is a plain string. In the flow-list form (`["psql", "-h", "db", ..., "-1", "-f", "/docker-..."]`) `-1` is preceded by `"` and the `-f ... path` substring never appears, so a correct file fails G3 and the builder will loosen the regex. Design 2 gives the command only as a shell string and never says which compose form. Fix: in Design 1 or 2 say `migrate.command` is a single-line plain string (Compose splits it shell-style), and have G3 read the value after `command:` on that line.

3. **low.** Text rules above G1. "Lines starting with `#` are dropped before counting" and "slice from `^services:$` to the next line matching `^\S`" do not say which comes first. A column-0 comment between two services matches `^\S` and cuts the slice short, so `frontend` goes missing from "services are exactly [...]". Fix: state "drop comment lines first, then slice".

4. **low.** R3 file reading. (a) Only `*.png` and `*.svg` are skipped as binary; any other non-UTF-8 file (an `.ico`, a font, a fixture, `backend/.benchmark-results/`, which is gitignored) raises `UnicodeDecodeError`. Today the tree has only `hero.png`, `og-image.png`, but the gate should not break on the next asset. (b) In a git worktree `.git` is a file, not a directory; skipping dirs named `.git` still reads it. (c) The IPv4 regex needs boundaries, `(?<![\d.])...(?![\d.])`, or `10.0.2.2` matches inside a longer dotted number (the example address was written as one by the grader; reworded by the main session, see Build amendment B1) and version strings like `1.2.3.4.5` produce false hits. (d) `BACKLOG.md` is gitignored (`.gitignore:34`), so in CI it does not exist, and round-1 decision 11 ("R3 covers BACKLOG.md") holds only on homeserver. The same fact means the `og-image.png` follow-up in Design 4 and "Out of scope" never reaches the PR. Fix: open files with `errors="ignore"` (or skip on decode error and count skips), skip any entry named `.git`, add the boundaries, and put the `og-image.png` follow-up in `handoff.md` as well.

5. **low.** G3 `depends_on` check. "`backend` has `condition: service_completed_successfully`" does not say it sits under `migrate:`. A file with that condition under `db:` or any other key passes, and the invariant "`migrate` runs before the backend starts" is then unasserted. Fix: assert the two lines `migrate:` and `condition: service_completed_successfully` appear in that order inside the `backend` block's `depends_on`, and `db:` with `condition: service_healthy` inside `migrate`'s.

6. **low.** G2 compares call kwargs with literals (`"off"`, `400`, `"qwen4-35b-a3b"`) but the module reads `LLM_*` from the pytest process env at import. A shell or CI step that exports `LLM_MODEL`, `LLM_MAX_TOKENS` or `LLM_REASONING_EFFORT` fails G2 for the wrong reason. G1 already proves the defaults in a scrubbed subprocess. Fix: G2 sets the three constants with `monkeypatch.setattr` to the literals before the calls, and G1 keeps the default check.

7. **low.** R4 and "`-1` is safe". R4 runs `schema.sql` twice through psycopg on an autocommit connection. That shows the file contains no statement that refuses a transaction block (confirmed: the only `BEGIN`, `schema.sql:67`, is inside a `$$` function body), but it does not run `psql -1 -f` or `migrate`. The invariant "`migrate` applies `schema.sql` on every deploy" is proven by C2 (manual, not frozen) and by G3 strings only. Accepted since the test image has no `psql`; the PR body must show C2's two `migrate` exit codes (the plan says so). No change needed beyond keeping C2's output mandatory.

#### Cross-check additions (after reading the invariants and scope files)

8. **low** (from invariants #4). G7 keeps secret names out of the frontend and limits `api_key` in `llm.py`, but nothing gates log calls. `DATABASE_URL` holds the password and `db.py` reads it. Fix: add to G7 that no `logger.*` or `print(` line in non-test `backend/` contains `DATABASE_URL`, `LLM_API_KEY`, `DB_PASSWORD` or `api_key`; or the plan says that rule is review-checked only.

9. **low** (from invariants #5, tightens G7). "Exactly 1 line contains `api_key`" depends on how `OpenAI(...)` is wrapped. Fix: count the exact string `api_key=LLM_API_KEY` (once) instead of the bare word.

10. **low** (from scope #2). C2 and admin step 7 say "`migrate` exited 0" from `compose ps`. Plain `ps` hides exited containers, so neither the README claim nor C2's check can be read that way. Fix: C2 pastes `ps -a`; step 7 uses `ps -a`. This also makes the "second `up -d` re-runs `migrate`" check readable.

11. **low** (from scope #5). `migrate` is built from the postgres image, which declares a data `VOLUME`; each recreate leaves an anonymous volume. Fix: add `tmpfs: [/var/lib/postgresql/data]` to `migrate` and assert 1 `tmpfs:` under `migrate` in G3, or log it as a known cost.

12. **low** (from scope #7). G4 already asserts 0 `external:` and `networks: !override [default]`, but the plan leaves the top-level `llm` removal form open. Fix: name `networks: !reset {}` (or the form C1 proves) in Design 1 so G4's text asserts have one form to match.

SAME AS invariants #3: my 5.
SAME AS invariants #2 (partly): R3 cannot check the admin-user and SSH-alias needles in CI. Agree; the plan must not call that half gated. Add to my 4(d) that R3's needle half is homeserver-only.
DISPUTE scope #6: the plan already files R3 under "Regression checks (pass before and after)" and "Done when" counts only G1-G7 as failing-first, so the plan does not call it a failing-first gate. Agree C3 is the failing-first proof; at most a one-line wording fix, not a finding. Severity stays low.
Not gates, no comment: invariants #1, #6, #7; scope #1, #3, #4.

### scope

Round-1 findings checked against the plan body: all "Applied" items landed (healthcheck `-h`, `install -d -o apps`, restart policies, `-1`, G3/G4 slicing and counts, og tags and SVG line, G6 scope, R1 fast tier, `PRIVACY_EXTRA_NEEDLES`, dropped-clause list, C1/C2 additions). The plan text holds no admin user name or SSH alias. Compose shape passes `deploy-app`'s port check (frontend gives `host_ip` 127.0.0.1; `expose` is not `ports`) and follows the template. 0 high, 3 medium, 4 low.

1. **medium.** Design 5 steps 1-4, admin order. `deploy-app` (`/usr/local/sbin/deploy-app:21-27`) does `git checkout --detach origin/main` and then needs `compose.yaml` in the folder. Until this branch is merged, `main` has no `compose.yaml`. Step 1 clones `main`, so step 4 fails with "No .../compose.yaml". The plan says deploy happens "after the user merges" only in the Goal. Fix: say in Design 5 and README that steps 1-5 run after the merge, or that step 4 is `sudo deploy-app phonetic-chess <branch>` to try it earlier. Put step 5 (`projects.conf`) after step 4 succeeds, as now.

2. **medium.** Design 5 step 7 and C2/C1 wording. The checklist says `deploy-app`'s `compose ps` shows "`migrate` exited 0". `deploy-app` ends with `docker compose ps` (line 48) with no `-a`, and Compose `ps` hides exited containers by default. `migrate` never shows there, so the admin cannot read that check from `deploy-app`'s output. Fix: step 7 says to run `sudo -u apps -H docker compose -f /home/apps/stacks/phonetic-chess/compose.yaml ps -a` (or `cd` there first), and expects `migrate` Exited (0). Have C2 paste both `ps` and `ps -a` so the README claim is proven on dev.

3. **medium.** Design 4, invariant rewrite 3 (CI/deploy), dropped clauses. The user approved rewriting invariants that name AWS, Caddy, 8080, Parameter Store or Groq. "Never reads, prints or changes `backend/.env`" and "never prints environment, compose config or container logs" name none of those. Dropping them is a change to an invariant the approval may not cover (AGENTS, Stop and ask: Invariants). The plan decides it alone and only lists it in the PR. Fix: keep both as one sentence about any script or CI step in the repo (for example "No script or CI step in the repo prints environment, compose config, container logs or `.env`"), or raise them to the user as an explicit question before build. The "one deploy at a time", "off until `DEPLOY_ENABLED`" and Parameter Store clauses are fine to drop as listed.

4. **low.** Design 1, A2/A1. Only 8091 is checked for a free port (A1). 8090 on the apps side is fixed in the file and in `projects.conf`, and nothing checks that no other client stack holds it. A clash makes `frontend` fail to start after `migrate` has run. Fix: add to admin step 4 (or a step 0) `ss -ltn | grep ':8090 '` must print nothing; say that other stacks must not use 8090.

5. **low.** Design 2, `migrate` built from `db.Dockerfile`. That image is the postgres image, which declares `VOLUME /var/lib/postgresql/data`. Each `migrate` container gets an anonymous volume, outside `/data/clients`, and a schema edit (image rebuild, container recreate) leaves the old one behind. Fix: add `tmpfs: [/var/lib/postgresql/data]` to `migrate` (assert one `tmpfs:` under `migrate` in G3), or note it as a known cost.

6. **low.** Gates, R3 and new invariant 2 (public repo). R3 is filed under "pass before and after". A grep of the tree today finds only 127.0.0.1, 0.0.0.0 (and path data in `*.svg`, which R3 skips), so R3 passes before the work exists. The invariant is new, so AGENTS ("A gate that passes before the work exists is not a gate") applies. In CI it is also blind to its main needles, because `PRIVACY_EXTRA_NEEDLES` is unset there. Fix: say plainly in the plan that R3 is a guard for later commits, not a failing-first gate; the failing-first proof of this goal is C3 on the diff. Do not count it toward "G1-G7 seen failing first".

0. Cross-check additions are numbered 8-12 at the end.

7. **low.** Design 1, `compose.dev.yaml`. "The build picks the tag form that C1 proves" leaves the top-level `llm` removal undecided, while G4 already asserts 0 `external:` and `networks: !override [default]`. On Compose 2.40 `networks: !reset {}` at top level of the override is the plain form. Fix: name the form in the plan now (`!reset` on the top-level `networks`), and keep C1 as the proof; if it fails, the builder logs a decision instead of switching silently.

#### Cross-check (after reading the invariants and gates files)

8. **medium** (from gates #1). Design 4 new invariant 2 says git never holds "a hostname or Tailscale name for the box", and R3 asserts 0 `tailscale` in every file but `plans/` and itself. `docs/project.md` will hold the invariant text, so R3 fails on the PR's own docs. Fix: reword the invariant ("a private-network name for the box") so the word never enters `docs/project.md`.

9. **medium** (from gates #2). G3 reads `-1` and `-f /docker-entrypoint-initdb.d/01-schema.sql` as text. That holds only if `migrate.command` is a one-line plain string. Design 2 does not say the form. Fix: Design 2 states `command` is a single-line string; G3 reads the value after `command:`.

10. **medium** (from invariants #1, #2). The public-repo invariant is wider than its gate: the bare word `homeserver` is used throughout git, and in CI the name half of R3 is off (`PRIVACY_EXTRA_NEEDLES` unset). This sharpens my 6. Fix: the invariant says `homeserver` as a bare role word is allowed, and that the name half is checked only on the homeserver Verify and C3 runs; the same line goes in `handoff.md` and the PR body. Do not call it gated.

11. **low** (from gates #4d). `BACKLOG.md` is gitignored, so the `og-image.png` follow-up in Design 4 and "Out of scope" never reaches the PR, and R3 does not see it in CI. Fix: also put the `og-image.png` follow-up in `handoff.md`.

12. **low** (from gates #4a-c, #3). R3 reads files with no decode guard, reads the worktree `.git` file, has no IPv4 boundaries, and the comment-then-slice order is unstated. Fix as the gates file says: `errors="ignore"`, skip any entry named `.git`, add boundaries, drop comment lines before slicing.

SAME AS invariants #3 and gates #5: the `service_completed_successfully` assert must sit under `migrate:` in backend's `depends_on`. Not in my list; accept their fix. SAME AS gates #7: nothing to add; C2's two `migrate` exit codes stay mandatory (they also back my 2).

DISPUTE invariants #7: `down -v` is limited to project `phonetic-chess-dev`, a volume this feature creates, and the base compose uses a bind path, not a volume, so a mistaken base-name `down -v` removes nothing. Pasting `docker volume ls` first is cheap and harmless; severity low, not a Stop-and-ask. DISPUTE invariants #6 (`off` vs `none`): not a data change; old rows keep `none`; one PR line is enough.

## Decisions round 2

### invariants

1. **Applied.** The bare word `homeserver` is allowed in the invariant and as A11; full host names, domains and private-network names stay forbidden.
2. **Applied.** The invariant, Design 6, `handoff.md` and the PR body say the SSH-alias and admin-name half is checked only on the homeserver Verify and C3 runs, not in CI.
3. **Applied.** G3: inside backend's `depends_on:`, `migrate:` then `condition: service_completed_successfully`; likewise `db:` then `condition: service_healthy` in `migrate` (gates 5).
4. **Applied.** G7: 0 `logger.`/`print(` lines in non-test `backend/` name `DATABASE_URL`, `LLM_API_KEY`, `DB_PASSWORD` or `api_key`. Checked: 0 such lines today; `db.py:19` only reads `DATABASE_URL`.
5. **Applied.** G7 counts the exact string `api_key=LLM_API_KEY` once. Checked: `llm.py:29` has `api_key` in a comment that would have broken the old line count.
6. **Applied.** Design 3: old rows keep `none`, no backfill, stated in `docs/architecture.md` and the PR. Checked `schema.sql:84` (`NOT NULL` text, no CHECK).
7. **Applied.** C2 pastes `docker volume ls` for project `phonetic-chess-dev` first; `down -v` only on this branch's own volumes, anything else is stop-and-ask.
8. **Applied.** The invariant now says "private-network name", so `docs/project.md` holds no word R3 forbids.
9. **Applied.** R3 is named a guard for later commits, outside the failing-first count; C3 is the failing-first proof.
10. SAME AS gates 4.
- DISPUTE scope #3 (severity): **settled by keeping the clauses** in adapted form (scope 3), so it is not a Stop-and-ask item and the severity question is moot.

### gates

1. SAME AS invariants 8.
2. **Applied.** Design 1: `migrate.command` is one plain string on one line; G3 reads that `command:` line's value.
3. **Applied.** Comment lines are dropped first, then slicing.
4. **Applied.** R3 reads with `errors="ignore"`, skips any entry named `.git`, bounds the IPv4 regex, and skips the gitignored local files so CI and homeserver scan the same set. Checked `.gitignore:34`: `BACKLOG.md` is not in git, so round-1 decision 11's "R3 covers `BACKLOG.md`" is withdrawn (it can leak nothing), and the out-of-scope list also goes to `handoff.md` and the PR body.
5. SAME AS invariants 3.
6. **Applied.** G2 sets the three `LLM_*` constants to the literals with `monkeypatch.setattr`; G1 keeps the default check.
7. **Applied.** No body change needed: C2's `migrate` exit codes (both runs) are already required in the PR body.
8. SAME AS invariants 4.
9. SAME AS invariants 5.
10. SAME AS scope 2.
11. SAME AS scope 5.
12. SAME AS scope 7.
- DISPUTE scope #6: **settled**, wording fix only (invariants 9); severity low.

### scope

1. **Applied.** Design 5: admin steps run after the merge to `main`, because `deploy-app` checks out `origin/main`. No branch-ref shortcut: dev first, then `main`.
2. **Applied.** Step 7 reads `migrate` Exited (0) from `sudo -u apps -H docker compose -f .../compose.yaml ps -a`; `deploy-app`'s closing `ps` hides it. C2 pastes `ps` and `ps -a`.
3. **Applied another way.** Both clauses are kept, adapted: the stack `.env` is never committed, printed or copied into an image; no script, CI step or documented command prints environment, `.env`, compose config with secrets filled in, or container logs into git or a PR. G5 adds 0 `printenv`/`compose config`/`compose logs`, G7 checks `.env` in `backend/.dockerignore` (verified there today), and C1 pastes only extracted facts. "One deploy at a time" is dropped as a repo rule: the repo has no deploy step left to serialize. README states deploy-watch's `flock` as a fact.
4. **Applied.** Admin step 4 first checks `ss -ltn | grep ':8090 '` prints nothing.
5. **Applied.** `migrate` gets `tmpfs: [/var/lib/postgresql/data]`, asserted in G3. Checked: `db.Dockerfile` is `FROM postgres:16-alpine`, which declares that `VOLUME`.
6. SAME AS invariants 9.
7. **Applied.** Design 1 names `networks: !reset {}`, cites the main session's 2026-12-25 `config --format json` proof, and G4 asserts that line. If C1 fails on the real files, the build logs a decision.
8. SAME AS invariants 8.
9. SAME AS gates 2.
10. SAME AS invariants 1 and 2.
11. SAME AS gates 4.
12. SAME AS gates 4 and 3.
- DISPUTE invariants #7: **settled.** Low, not Stop-and-ask: the volume belongs to this feature. The `volume ls` check is still taken (invariants 7).
- DISPUTE invariants #6: **settled.** Agreed: one line in the PR and in `docs/architecture.md` (invariants 6).

## Review round 3

_Merged by the main session from three lens files (changed parts only). Last grading round._

### invariants

Round-2 invariants findings 1-10 and the applied scope/gates items that touch invariants (3 adapted clauses, `-h` health, `migrate:` depends_on, `homeserver` role word, CI-blind name half, R3 guard wording, reworded private-network text) checked in the plan body: all landed.

1. **medium.** Gate G7, last-but-two clause ("in non-test `backend/` (outside `tests/`), 0 lines with `logger.` or `print(` contain `DATABASE_URL`, `LLM_API_KEY`, `DB_PASSWORD` or `api_key`"). The Verify recipe (Design 6) builds the venv inside the container at `/repo/backend/.venv`, so the walk reaches `site-packages` (the `openai` SDK has `logger.` lines and `api_key` words). The gate then fails for the wrong reason, or the builder narrows it late. R3 already skips `.venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `dist`, but G7 does not say so. Fix: G7 scans only `*.py` files in `backend/` and skips `tests/`, `.venv`, `__pycache__`, `.benchmark-results`, `vendor/`; state the same skip list as R3.

3. **medium.** (from scope #1) Design 4 invariant rewrite 2 says "Nothing is reachable beyond localhost" and Open questions says the same, but `backend` joins the shared `llm` network, so its unauthenticated API is reachable from other stacks on that network. AGENTS Stop-and-ask lists "anything that makes the API reachable beyond localhost". I missed this. Fix: as scope #1 (reword to "No host port is published beyond `127.0.0.1`", log the network join in the PR body for the user to confirm).

4. **low.** (from scope #2) The kept "prints environment/.env/compose config/logs" clause is gated only for `ci.yml` (G5). Docs are not gated. Fix: say docs are review-checked only, or scan fenced code blocks.

5. **low.** (from gates #2, extends my 1) G7's log-call check is line-based; multi-line `logger.info(\n ..., LLM_API_KEY)` passes. Fix: walk the call's parens or word it as single-line only.

6. **low.** (from gates #3) R3 skips `*.svg` for the name needles too, so a needle in `og-image.svg` is missed. Fix: skip `*.svg` for the IPv4 check only.

SAME AS gates #1 (high, not on my lens but it weakens the stale-secret-name invariant checks): G6 drops `#` lines, so Groq/AWS names left in comments and Markdown headings pass. Agree; fix: G6 counts raw text.
SAME AS gates #4: C3 needs a pass rule per pattern. Agree, low.

2. **low.** Design 4 new invariant 2, last sentence ("In CI, R3 checks the address part only"). R3 also checks `tailscale` and `\.ts\.net` in CI (those are not env needles), so the sentence understates the CI check and the "checked only on homeserver" claim could be read as covering them. Fix: reword to "In CI, R3 checks addresses and the private-network words only; the SSH-alias and admin-name part is checked only where `PRIVACY_EXTRA_NEEDLES` is set."

### gates

Round-2 gates findings 1-12 checked in the plan body: all landed (private-network wording, one-line `migrate.command`, drop-comments-then-slice order, R3 reading rules, `depends_on` order asserts, G2 monkeypatch, `ps -a`, `tmpfs`, `networks: !reset {}`, G7 log and `api_key=LLM_API_KEY` asserts). Changed gates checked: fail today (G1-G7: no `compose.yaml`, Groq names, 2 jobs), pass after, numbers checkable, no git/psql/YAML lib/network needed, `REPO_ROOT` works at `/repo` and on the runner. R1 matches `llm.py:97-117`. Findings below.

1. **high.** Text rules above G1 versus G6 (and G7's `.env.example` / `llm.py` reads). "Lines whose first non-blank character is `#` are dropped first" applies to G3-G7. G6 is a stale-name gate, and most stale names sit in `#` lines: `.env.example:6,8,9` (`docker-compose.yml`, Groq key), `llm.py` Groq comments (`llm.py:9-29`, lines Design 3 says to rewrite), `backend/scripts/testdb.sh` header, `ci.yml:1-2,57-58` (AWS), and every Markdown heading in `README.md` and `docs/` (`# ...`, e.g. an "AWS setup" heading). With comments dropped, G6 passes with all of those left in place. Round-1 decision 17 was meant to catch exactly these. G6 would also pass today for `.env.example` and for the ci.yml header. Fix: exempt G6 from the comment rule (count over raw text), and say so in the text rules ("G3-G5 and G7"). The G6 test file's own words are safe: it lives in `backend/tests/`, outside G6's scan. The planned `compose*.yaml` header must then avoid the six words, which Design 1 already does for ports.

2. **low.** G7 log-call check. "0 `logger.`/`print(` lines name `DATABASE_URL`, `LLM_API_KEY`, `DB_PASSWORD` or `api_key`" is line-based. Every `logger.info(` in `llm.py` (356, 381, 400, 411, 526, 532) and `sessions_ops.py` (213, 264, 285, 305) puts its arguments on the next lines, so `logger.info(\n "...", LLM_API_KEY)` passes. The plan admits it is a guard ("0 today"), but states it as the invariant's gate. Fix: scan the full text of each call, from `logger.` or `print(` to the matching `)` (a paren-depth walk, 10 lines of Python), or word it as "single-line calls only; review covers the rest".

3. **low.** R3 skips every `*.svg` for the name needles as well as the IPs. The skip exists only because `icons.svg` path data looks like IPv4s. A needle (admin name, SSH alias) in an SVG, such as `og-image.svg`'s `<text>` line, is never found, and that file is the one Design 4 edits. Fix: apply the `*.svg` skip to the IPv4 check only; scan SVGs for the needles and `tailscale`/`.ts.net`.

5. **medium.** (from invariants #1) G7 log-call scan walks "non-test `backend/`". The Verify recipe makes the venv at `/repo/backend/.venv`, so an unbounded walk reads `site-packages` (SDK `logger.` lines, `api_key` words) and fails for the wrong reason, or gets narrowed late. Fix: scan only `*.py` under `backend/`, skipping `tests/`, `.venv`, `__pycache__`, `.benchmark-results`, `vendor/`, the same skips as R3. Combine with my 2 (whole-call scan).

SAME AS invariants #2: the CI sentence in new invariant 2 should name the `tailscale`/`.ts.net` words as CI-checked (adds to my 3: the SVG skip is a second hole in the name check).
SAME AS scope #2 (in part): the kept "prints environment ..." clause is gated only in `ci.yml` (G5). For README and `docs/project.md` either say review-checked, or gate fenced blocks; with my 1, a fence gate must drop `#` lines inside the fence.
No dispute with scope #1 (not my lens; no gate depends on it).

4. **low.** C3. "Only the allowed IPs may appear" gives no pass rule for the other six patterns, and the `(api[_-]?key|password|token)\s*[:=]\s*[A-Za-z0-9_-]{12,}` pattern will match legitimate added test lines (for example sentinel assignments in G1/G7). Fix: say the expected result is "0 hits except those listed and explained in the PR body", and paste the count per pattern.

### scope

Checked: every applied round-2 decision (invariants 1-9, gates 2-6, scope 1-7) is in the plan body. Compose 2.40 shape runs: `deploy-app` (`/usr/local/sbin/deploy-app:27-47`) accepts it (frontend `host_ip` 127.0.0.1, `expose` is not `ports`), it matches `~/templates/client-compose.yaml`, and the `projects.conf` row matches the field order in the pipeline README. 0 high, 1 medium, 1 low.

Cross-check (after reading the invariants and gates files): no DISPUTE. SAME AS invariants #1 and #2 and gates #1-#4 are not in my list; I accept them. Additions they made me see:

- gates #1 (high) confirmed against the plan text: the comment rule is listed for "G3-G7" (line 123), and the stale Groq/AWS/`docker-compose` names sit in `#` lines (`.env.example`, `llm.py` comments, `ci.yml:1-2,57-58`). G6 then passes with them left in place. This also weakens my 2: any docs-side print rule built on the same text rules would skip `#` lines too, so fix 2 must say "fenced code blocks" counted over raw text.
- gates #4 (C3 pass rule) bears on my 1: the `llm` join and any new IP-like or key-like line need an explained-in-PR rule, so "expected result" for C3 must be stated.
- invariants #2 and gates #3 agree with the plan's claim that the name half is homeserver-only; the plan should not call R3 a full guard for SVGs (`og-image.svg` is the file edited).

1. **medium.** Design 1 `backend` (`networks: [default, llm]`), Design 4 invariant rewrite 2 (line 76: "Nothing is reachable beyond localhost"), and "Open questions" (line 170: "nothing reachable beyond localhost"). The template says every client `web` service joins the shared `llm` network (`client-compose.yaml:10,26`). Joining makes `backend:5001` reachable from every other container on that network, with no auth on the API. AGENTS "Stop and ask" lists "anything that makes the API reachable beyond localhost". The plan decides this alone and writes an invariant sentence that is false as worded. Fix: reword the invariant to "No host port is published beyond `127.0.0.1`" and drop "Nothing is reachable beyond localhost" from line 170; list the `llm` network join in the PR body as an assumption the user confirms (the template prescribes the join, but the plan should say the API is visible to the other stacks on that network). Alternative if the user refuses: no change to the stack can avoid it, since the LLM URL is only reachable through that network.

2. **low.** Design 4 rewrite 3, the kept clause "No script, CI step or documented command in the repo prints environment, `.env`, compose config with secrets filled in, or container logs". Only `ci.yml` is gated (G5: 0 `printenv`, `compose config`, `compose logs`). `README.md` and `docs/project.md` are not scanned, and cannot be by plain word count because the invariant text itself holds those words. Fix: say in the invariant (and PR body) that for docs the clause is review-checked only, or gate it on fenced code blocks of `README.md` and `docs/project.md` (0 `compose config`, `compose logs`, `printenv` inside ``` fences).

## Decisions round 3

### invariants

1. **Applied.** G7's log scan reads only `*.py` under `backend/`, skipping `tests/`, `vendor/`, `.venv`, `__pycache__`, `.pytest_cache`, `.benchmark-results`, so the Verify venv at `backend/.venv` is never read.
2. **Applied.** New invariant 2 now says CI checks addresses and the private-network words; only the SSH-alias and admin-name part needs `PRIVACY_EXTRA_NEEDLES`.
3. **Applied.** Not a new Stop-and-ask: the user's brief names the `llm` join as done-criterion 1, and the user's own template puts the web service on that network. It is a bridge on the same host. Rewrite 2 now says: no host port beyond `127.0.0.1`; besides its own stack, only containers on `llm` can reach `backend:5001`, by the template's design. The Open questions line no longer says "nothing reachable beyond localhost". New A12 logs the join, and the PR body names it so the user can object. Narrowed cheaply: checked the plan, only `backend` joins `llm`. Design 1 says so, and G3 asserts exactly 1 `networks:` line in the services slice, under `backend`.
4. **Applied.** The kept clause says `ci.yml` is gated by G5 and docs are review-checked only. A fence gate is not added: one more parser for a rule that review covers.
5. **Applied.** G7 reads each `logger.`/`print(` call whole, up to its matching `)` by paren depth, so wrapped calls are covered.
6. **Applied.** R3 skips `*.svg` for the IPv4 check only. SVGs are scanned for the env needles and `tailscale`/`.ts.net`.
- SAME AS gates #1: see gates 1. SAME AS gates #4: see gates 4.

### gates

1. **Applied.** G6 counts over raw text, comments and Markdown headings included. The text rules now name G3, G4, G5 and G7 only, and the compose header comments avoid G6's words. G6 still fails today (the files it forbids exist).
2. SAME AS invariants 5.
3. SAME AS invariants 6.
4. **Applied.** C3 runs each pattern on its own and pastes its count. Expected is 0 per pattern, except allowed IPs and hits the PR body lists and explains (such as a test sentinel). The extra-needle pattern has no exceptions.
5. SAME AS invariants 1.
- SAME AS invariants #2 (in gates): see invariants 2 and 6. SAME AS scope #2 (in part): see invariants 4.

### scope

1. SAME AS invariants 3.
2. SAME AS invariants 4.

## Build amendments

- **B1** (2026-12-25, main session, during gates). R3 scans `plans/` for IPv4 strings, and `## Review round 2`, gates #4, held a grader's made-up example that is shaped like an address (a longer dotted number containing `10.0.2.2`). R3 failed on it before any work, so R3 could not be a passing guard as specified. Fix: the example in that review line is reworded in prose; no gate, check or design changed. Re-graded in Review round 4.

## Review round 4

_Build amendment B1 only. Merged by the main session. No cross-check: three short files, all low or none, no disputes._

### invariants

Scope: Build amendment B1 and the reworded review line (decision 4 text, plan line 421).

1. **low.** `## Build amendments` B1, rationale. B1 says R3 failed on the grader's example. `test_public_repo.py` `IPV4` has `(?<![\d.])...(?![\d.])`, so a longer dotted number never matches, and the tree's remaining `1.2.3.4.5` mentions (lines 401 and 421) do not hit either. I found no non-allowed IPv4 match in `plans/`. So the reword is harmless, but the reason B1 gives is true only for the pre-boundary regex. Smallest fix: add "(before the boundary fix)" to B1. Optional.

No invariant, gate, check or design changes. R3 is not weakened: `plans/` is still scanned for IPv4 (`test_r3_only_allowed_ip_addresses` has no `plans/` exemption), the allowed set is unchanged, and the needle test is untouched.

### gates

Scope: Build amendment B1 and the reworded round-2 gates #4 line.

none.

Checked, no finding: every dotted-number string left in `plans/` is an allowed address or a five-part version string (`1.2.3.4.5`, plan lines 401 and 421). The `IPV4` boundaries in `backend/tests/test_public_repo.py` reject the five-part string, so R3 passes for the right reason. R3 is unchanged from the plan: allowed set (127.0.0.1, 0.0.0.0, 10.0.2.2, 172.17.0.2), boundaries, `errors="ignore"`, `.git` skip, `plans/` scanned for IPs and env needles, `plans/` skipped only for the private-network words. I could not run pytest (no shell tool); this is a read-and-grep check.

### scope

Scope: Build amendment B1 and the one review line it rewords (gates #4, item 4, line 421).

1. **low.** `plans/homeserver-qwen.md`, B1 text. It says the rewording makes R3 pass, but it does not say that the two remaining `1.2.3.4.5` strings (lines 401, 421) are safe only because R3's regex has boundaries (`(?<![\d.])...(?![\d.])`, `test_public_repo.py:21`) and `10.0.2.2` is in `ALLOWED_IPS` (line 19). The amendment is correct today. Smallest fix: none needed. Optionally add one clause to B1 naming that dependency, so a later regex change does not reopen it.

Checked, no finding:
- Smallest fix: yes. Only the example in the one review line changed. No gate, check or design touched.
- Meaning of the grader's finding: unchanged. The point (c), that the regex needs boundaries, and the Fix text are intact.
- Beyond that line: nothing else in the plan is altered. B1 is appended under `## Build amendments`.

## Decisions round 4

_Decided by the main session (two low findings on a one-line amendment; logged as a process deviation in the PR)._

- invariants 1 (low): **Rejected.** The grader says the boundary regex would not have matched the old example. It did: the example was itself a valid four-part address (each part under 256) between backticks, and R3 printed it as a disallowed match before the reword (session log, 2026-12-25). B1's reason stands.
- scope 1 (low): **Rejected**, same evidence. The five-part version strings pass R3 because of the boundaries, which B1 does not touch; nothing to add.
- gates: none.
