# per-app-llm-network: own LLM network and key, no `apps` user

_Status: draft 2026-12-25. Risk: high._

Asked by the user: "remove the apps role if not needed anymore, and anything associated with it if not needed. keep dev role so that I can use it for building". For reaching the LLM securely they picked "Per-app networks", then "Write the plan".

Server facts (done in another repo, not work here): the `apps` user is gone. `sudo deploy-app <name>` runs each client stack as root from `/srv/stacks/<name>` (root-owned, mode 700). `/data/clients` is root-owned. `dev` is unchanged. Each app gets its own internal Docker network `llm-<name>`; the LLM container joins each with alias `llm`. llama-server checks per-app keys (`--api-key-file`); each key sits in its stack `.env` as `LLM_API_KEY`. Shared names used here unchanged (no reason found to change one): `/srv/stacks/phonetic-chess`, `llm-phonetic-chess`, alias `llm`, `LLM_API_KEY`.

## Goal

1. **`compose.yaml` joins a network that will not exist.** The backend joins the shared external `llm`; the server now makes `llm-phonetic-chess` instead, so `deploy-app` would fail. The shared network is also why other client stacks can reach `backend:5001` today.
2. **The LLM will refuse the app without a key.** A missing key must stop the stack loudly. Otherwise every call gets HTTP 401, and every AI move quietly turns into an engine fallback.
3. **Dev runs need a key too.** Dev reaches the shared LLM at `http://10.0.2.2:8080/v1`, which will check keys.
4. **Docs and comments name the `apps` user.** README admin steps use `sudo -u apps` and `/home/apps/stacks`. Those steps no longer work.

**Done when**
- G1-G6 seen failing first, then pass. R1-R5 pass. Verify passes (Docker on homeserver, and CI).
- C1-C6 output is in the PR body, including the dev run with a Qwen AI move with `outcome = 'ok'`.
- The rule changes below are approved by the user before the build edits `docs/project.md` Invariants.

## Design

### 1. Network (`compose.yaml`)

- `backend`: `networks: [default, llm-phonetic-chess]`. No other service gets a `networks:` key.
- Top level: the shared `llm` entry is replaced by:
  ```yaml
  networks:
    llm-phonetic-chess:
      name: llm-phonetic-chess
      external: true
  ```
  The key equals the name, so no reader confuses it with the old shared `llm`. Docker sees the same network either way. `name:` pins it against any project prefix. No `internal: true` here: the server makes the network internal, and the compose spec rejects other attributes on an external network.
- `LLM_BASE_URL: http://llm:8080/v1` stays: the LLM answers as `llm` on our network. The service list stays `[db, migrate, backend, frontend]`, so no service of ours is named `llm` and the alias has nothing to clash with.
- Header comment: stack folder `/srv/stacks/phonetic-chess`, run by root through `sudo deploy-app phonetic-chess`. It follows the template. "apps stack" becomes "deployed stack" (A3).
- Effect: other client stacks can no longer reach `backend:5001`. Only our stack and the LLM container share a network with it.

### 2. Key (`compose.yaml`, `llm.py`)

Checked: `env_file: .env` already gives the backend the whole stack `.env`. `llm.py:17` reads `LLM_API_KEY` (placeholder `not-needed` when unset or empty). `llm.py:43` passes it as `api_key=` to `OpenAI(...)`. The SDK sends it as `Authorization: Bearer <key>`, the header `--api-key-file` checks. C6 confirms this in the installed SDK source. So no code change.

Decision: add `LLM_API_KEY: ${LLM_API_KEY:?set LLM_API_KEY in .env}` under backend `environment:`. Why:
- A missing key gives 401. `llm.py` maps 401 (`APIStatusError`) to `TimeoutError`, so the human gets `llm_unavailable`, and each AI move falls back to `rank_moves`. The game would look fine while never using the LLM. With `:?`, `docker compose up` refuses to start, and the error names the variable (C2).
- "A missing value stays null" is about stored data (token counts, retry counts). The placeholder is config, and with `:?` a stack can never reach it. It stays only for a backend run outside Docker, where it lets the SDK start. A 401 there is stored as a transport attempt with `status_code` 401, which is true, not a guess.
- Cost to the dev run: `compose.yaml` is read before the override, so a dev run also needs the key. It needs one anyway once keys are checked (Design 3).

The value comes only from `.env`, never a literal in a compose file. `llm.py`: only the stale comment at lines 15-16 changes ("The server checks no key") to say the stack `.env` holds this app's key, and the placeholder exists only so the SDK starts outside Docker. Line 11's "apps stack" also becomes "deployed stack". The new comment must not contain the text `LLM_API_KEY`: R4 counts exactly 2 such lines.

### 3. Dev run (`compose.dev.yaml`, root `.env`)

- Code unchanged. `networks: !reset {}` and `backend.networks: !override [default]` already drop every top-level network, the new one included (C1 proves it on the real files). Header comment: "no external llm network" becomes "no external `llm-phonetic-chess` network", and its two "apps stack" phrases become "deployed stack" (A3).
- No key line in `compose.dev.yaml`. Dev puts dev's own key, issued by the admin account, in the repo-root `.env` (gitignored). `compose.yaml` interpolates it, and `env_file` passes it to the backend. Dev never holds the deployed stack's key, and cannot read `/srv/stacks` anyway (Q3).
- A backend run outside Docker reads `backend/.env`, which can hold the same line.

### 4. Docs and config text

- `.env.example`: header says the deployed stack keeps it in `/srv/stacks/phonetic-chess` with chmod 600, and a dev run at the repo root. The commented `# LLM_API_KEY=` becomes an uncommented, empty, required `LLM_API_KEY=`. Its comment says: the deployed stack uses the app's own key, a dev run uses dev's own key, and never the same key in both.
- `README.md`:
  - Dev run: the root `.env` needs `DB_PASSWORD` and `LLM_API_KEY`. "no external `llm` network" becomes `llm-phonetic-chess`.
  - Environment Variables: `LLM_API_KEY` is required, and `up` refuses to start without it.
  - Deployment: "run by root through `sudo deploy-app`, from `/srv/stacks/phonetic-chess`".
  - One-time setup, rewritten, with no `sudo -u apps` and no `/home/apps`. First, a list of what the server runbook (the admin account) must already have done: the internal network `llm-phonetic-chess` with the LLM container on it as `llm`; this app's key added to llama-server's key file; `/srv/stacks` and `/data/clients` root-owned. No runbook commands are written here. Then the steps:
    1. `sudo git clone ... /srv/stacks/phonetic-chess`, then `sudo chmod 700` it.
    2. `sudoedit` its `.env` from `.env.example`. If the stack ran before, keep the old `DB_PASSWORD` unchanged: Postgres set it at init and ignores later changes. Add the app's `LLM_API_KEY`, then `sudo chmod 600`.
    3. `sudo install -d /data/clients/phonetic-chess/pg` (root-owned). Skip if it exists. Existing data stays.
    4. Port check and deploy, as today.
    5. `projects.conf`, as today. Skip if already listed.
    6. Tunnel, as today.
    7. Checklist: `sudo docker compose -f /srv/stacks/phonetic-chess/compose.yaml ps -a`. Then one AI move with a chat line, which proves the network, the alias and the key at once.

    A step whose result already exists is skipped.
  - Cost & Abuse: drop the "shared `llm` network" and name-clash text. Say instead: only the LLM container shares a network with the backend.
- `docs/architecture.md`: line 45 ("apps stack"); line 72 becomes "over its own internal network `llm-phonetic-chess`, where the LLM answers as `llm`"; lines 487-489, the key (required in stacks; the placeholder only outside Docker); lines 517-518, Deployment (root, `/srv/stacks`); lines 534-536, the network paragraph; lines 538-540, the dev run (no external network; dev's key in the root `.env`).
- `docs/project.md`:
  - Commands: line 58 says "deployed stack", and the dev-run comment needs `DB_PASSWORD` and `LLM_API_KEY`.
  - Stack, line 117: root, `/srv/stacks/phonetic-chess`, mode 700; the `.env` holds `DB_PASSWORD` and `LLM_API_KEY`.
  - Databases, line 99: "deployed stack", folder root-owned.
  - Invariants: as in Rule changes.
  - Models and Skills tables are not touched.
- `docs/gotchas.md`: the entry becomes `network llm-phonetic-chess declared as external, but could not be found`, same fix.
- `backend/tests/test_compose_files.py` docstring: describes the new network.
- `handoff.md`: rewritten whole. Drop the backlog line "other containers on the shared `llm` network can reach `backend:5001`".

## Invariants this keeps

One published port, on `127.0.0.1:8090` (dev: 8091). db/migrate/backend publish nothing. Limits on every service. db data under `/data/clients/phonetic-chess/`, backup labels, `${DB_PASSWORD:?}` 3 times. `migrate` runs in one transaction. One gunicorn worker. Secrets never logged or sent to the frontend: `LLM_API_KEY` stays out of the frontend block, the frontend source and every log call (R4). Missing values stay null. `LLM_MAX_RETRIES` ≤ 3. Every move legal, AI fallback unchanged. The test suite touches only the throwaway database. Public repo: no IP beyond the allowed ones, no key, no admin name, no alias (R2, C5).

## Rule changes (stop and ask)

All in `docs/project.md` Invariants. Each tag is "(Rewritten 2026-12-25, `plans/per-app-llm-network.md`.)".

1. **Network.** Old: "... Besides its own stack, only containers on the shared `llm` Docker network can reach `backend:5001`, by the template's design; `backend` is the only service on that network." New: "... `backend` is the only service on the external network `llm-phonetic-chess`, which the server makes internal and for this app alone, with the LLM container on it as `llm`. No service joins a network named `llm`. Besides its own stack, only the LLM container shares a network with `backend`." The first three sentences stay word for word.
2. **Template.** Old: "`compose.yaml` (the apps stack) follows ... and the DB password comes only from `.env`." New: "`compose.yaml` (the deployed stack) follows ... the DB password and the LLM key (`LLM_API_KEY`) come only from `.env`, and `up` refuses to start if either is missing (`${VAR:?}`)." The rest stays word for word.
3. **Public repo.** Old clause: "The service user `apps` and its paths may appear." New clause: "The stack folder `/srv/stacks/phonetic-chess`, the data folder `/data/clients/phonetic-chess/` and the network name `llm-phonetic-chess` may appear." The rest stays word for word.
4. **Security, no text change.** The LLM call now carries a real per-app key in the `Authorization` header, and a missing key stops the stack. The secrets invariant already covers `LLM_API_KEY`.

## Gates

All backend pytest, fast tier, unit, no YAML library. They use the text rules of `test_compose_files.py`: `#` lines are dropped first, then the file is sliced (G5 and G6 read raw text). Each fails on today's files.

- **G1** `test_compose_files.py`, network membership.
  - The backend block has exactly 1 line `networks: [default, llm-phonetic-chess]`.
  - Across the services slice, 0 lines match `^\s+networks:.*[\[ ,]llm[\],]` and 0 match `^\s+-\s+llm\s*$`.
  - Today the backend has `networks: [default, llm]`.
  - Replaces the `networks:` assert in `test_g3_backend_reaches_the_llm_and_waits_for_migrate`; the rest of that test stays.
- **G2** `test_compose_files.py`, the top-level `networks:` slice.
  - Exactly 1 key line (`^  \S+:`), and it is `  llm-phonetic-chess:`.
  - Under it, exactly 2 non-blank lines: `name: llm-phonetic-chess` and `external: true`.
  - 0 `internal:` in the file, and 0 `secrets:` (kept).
  - Replaces `test_g3_llm_network_is_external_and_no_secrets`.
- **G3** `test_compose_files.py`, the key.
  - The backend block has exactly 1 `LLM_API_KEY: ${LLM_API_KEY:?set LLM_API_KEY in .env}`.
  - `${LLM_API_KEY:?` appears exactly 1 time in `compose.yaml`.
  - db, migrate and frontend each have 0 `LLM_API_KEY`.
  - `compose.dev.yaml` has 0 `LLM_API_KEY`.
- **G4** `test_secrets_stay_server_side.py::test_g7_env_example_holds_no_value`: the uncommented, non-blank lines of `.env.example` are exactly `["DB_PASSWORD=", "LLM_API_KEY="]`. Tightened from 1 required line to 2, and still no value.
- **G5** new `backend/tests/test_no_apps_user.py`, raw text.
  - Files: `compose.yaml`, `compose.dev.yaml`, `.env.example`, `README.md`, `docs/project.md`, `docs/architecture.md`, `docs/gotchas.md`, `backend/controller_operations/llm.py`.
  - Case-insensitive count 0 for each of: `/home/apps`, `-u apps`, `-o apps`, `-g apps`, `apps stack`, `` `apps` ``.
  - `compose.yaml` holds `/srv/stacks/phonetic-chess` exactly 1 time. `README.md` holds it at least 1 time.
  - Today `README.md` alone has 6 `/home/apps`.
- **G6** `test_no_apps_user.py`, raw text, the same 8 files.
  - 0 matches of `` `llm`\s+(Docker\s+)?network`` and 0 of `network llm\b(?!-)`.
  - `docs/gotchas.md` holds `network llm-phonetic-chess declared as external` exactly 1 time.
  - Today README says "external `llm` network".

Regression (pass before and after; not failing-first):
- **R1** `test_g4_dev_override`: unchanged, plus `compose.dev.yaml` has 0 `llm-phonetic-chess`. The override keeps `networks: !reset {}` (1 line) and `networks: !override [default]` (1).
- **R2** `test_public_repo.py` stays green, run after `handoff.md` is rewritten.
- **R3** `test_llm_provider.py` G1 cases unchanged: unset or empty key gives the placeholder, and `K_SENTINEL` reaches the client.
- **R4** `test_secrets_stay_server_side.py`: `llm.py` has exactly 2 lines with `LLM_API_KEY` and 1 `api_key=LLM_API_KEY`. The frontend block has 0.
- **R5** The other `test_g3_*` tests unchanged: 4 services with limits, 1 port, db template, `${DB_PASSWORD:?` ×3, `networks:` counts `{db:0, migrate:0, backend:1, frontend:0}`.

## Checks (not pytest; output in the PR body)

- **C1** As `dev`, with scratch values on the command line (`DB_PASSWORD=x LLM_API_KEY=x docker compose ... config --format json`).
  - Dev merge: 1 port (`127.0.0.1:8091`), no external network, no `llm-phonetic-chess`.
  - `compose.yaml` alone: `llm-phonetic-chess` is external, the backend is on `[default, llm-phonetic-chess]`, and deploy-app's port check passes.
  - Only extracted facts go in the PR, never the config.
- **C2** Missing key fails loudly. Run `config` on `compose.yaml` with `DB_PASSWORD` set and `LLM_API_KEY` unset, and an empty env file (read `docker compose --help` for `--env-file` first). Expect a non-zero exit and an error that names `LLM_API_KEY`. Paste that line.
- **C3** Does the shared LLM check keys yet? Run `curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8080/v1/chat/completions`, with no key. The body is empty, so nothing is generated. 401 means keys are checked. Any other code means not yet.
- **C4** Dev run, the dev-first evidence. Same volume rules as `plans/homeserver-qwen.md` C2: paste `docker volume ls`, and run `down -v` only on this branch's own volumes.
  - `up -d --build` on 8091.
  - `docker compose ... exec backend python -c` prints only `llm._client.api_key != 'not-needed'` → True.
  - Play one single-player game with 1 human and 1 AI move. The AI ply's `llm_calls` row has `outcome = 'ok'` and `chosen_uci = moves.uci`. The move is legal on `pre_move_fen`. `ai_line` or `tone_summary` is non-NULL.
  - Then `down`.
  - If C3 was not 401: the PR says the shared LLM did not check keys at test time. Then the dev run proves only that the key reaches the backend, not that llama-server accepts it. If the admin had not yet issued dev's key, a throwaway non-secret value stood in.
  - The PR also says the dev run drops the network, so `llm-phonetic-chess` is first used by the first deploy (README step 7).
  - If C3 was 401 and dev has no key: stop and ask.
- **C5** Privacy grep of the diff, as in `plans/homeserver-qwen.md` C3: IPv4, private-network words, key patterns, and `PRIVACY_EXTRA_NEEDLES`. Counts only.
- **C6** In the Docker venv, read the `openai` source where `auth_headers` builds `Authorization: Bearer`. Put the file and line in the PR.

## Assumptions

- A1 The LLM stays reachable from dev at `127.0.0.1:8080` and `10.0.2.2:8080`, as the server's dev rules say today. The server change touches only container networks.
- A2 The server's template (`~/templates/client-compose.yaml`, still the old `llm` shape today) will move to `llm-<name>`. If its shape differs, the names in this plan win, and the PR says so.
- A3 "apps stack" in prose becomes "deployed stack". Only text in files this plan already edits changes. The `apps` fixture name in `test_compose_files.py` stays: it is an identifier, and renaming it is churn.
- A4 On rootful Docker, the postgres entrypoint runs as root and takes ownership of `pg`. So a root-owned `/data/clients/phonetic-chess/pg` works, and existing data keeps working.
- A5 llama-server's 401 body names no key, so `error_detail` in `llm_call_attempts` holds no secret.
- A6 The `llm.py` change is comments only. No behavior changes.

## Out of scope

- A startup check that the key works. A wrong (not missing) key still makes AI moves fall back. Only README step 7 catches it. → `BACKLOG.md`.
- Server runbook work: the network, `internal`, the alias, key files, `/srv/stacks`, the template.
- Rate limiting and open CORS, unchanged.
- `docs/project.md` Models and Skills tables (another open PR).
- `plans/` history that names `apps`.

## Open questions

- Q1 Rule changes 1-3 above: the network, the template and public-repo invariants. They need the user's yes.
- Q2 Security: the LLM call carries a per-app key, and a missing key stops `up` (`${LLM_API_KEY:?}`) instead of the silent placeholder.
- Q3 Security: dev gets its own LLM key from the admin account. It sits in the gitignored repo-root `.env`, which the nightly copy of `/home/dev/projects` includes. Dev never holds the deployed stack's key.

## Order of work

1. Wait for the answers to Q1-Q3, which the main session asks in one message.
2. Write G1-G6. Run them and show each failing for missing behavior. Commit them alone.
3. Edit `compose.yaml`, the `compose.dev.yaml` header, `.env.example` and the `llm.py` comments.
4. Edit the docs: README, `docs/architecture.md`, `docs/gotchas.md`, and `docs/project.md` (the approved rule text).
5. Run Verify in Docker, with `PRIVACY_EXTRA_NEEDLES` on the command line. Then C1, C2, C3, C5, C6. Then the C4 dev run.
6. Rewrite `handoff.md`. Push, then open the PR with the gates, checks, decisions, assumptions and open items.
