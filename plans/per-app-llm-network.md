# per-app-llm-network: own LLM network and key, no `apps` user

_Status: frozen 2026-12-25. Risk: high._

Asked by the user: "remove the apps role if not needed anymore, and anything associated with it if not needed. keep dev role so that I can use it for building". For reaching the LLM securely they picked "Per-app networks", then "Write the plan".

Server facts (done in another repo, not work here): the `apps` user is gone. `sudo deploy-app <name>` runs each client stack as root from `/srv/stacks/<name>` (root-owned, mode 700). `/data/clients` is root-owned. `dev` is unchanged. Each app gets its own internal Docker network `llm-<name>`; the LLM container joins each with alias `llm`. llama-server checks per-app keys (`--api-key-file`); each key sits in its stack `.env` as `LLM_API_KEY`. Shared names used here unchanged (no reason found to change one): `/srv/stacks/phonetic-chess`, `llm-phonetic-chess`, alias `llm`, `LLM_API_KEY`.

## Goal

1. **`compose.yaml` joins a network that will not exist.** The backend joins the shared external `llm`; the server now makes `llm-phonetic-chess` instead, so `deploy-app` would fail. The shared network is also why other client stacks can reach `backend:5001` today.
2. **The LLM will refuse the app without a key.** A missing key must stop the stack loudly. Otherwise every call gets HTTP 401, and every AI move quietly turns into an engine fallback.
3. **Dev runs need a key too.** Dev reaches the shared LLM at `http://10.0.2.2:8080/v1`, which will check keys.
4. **Docs and comments name the `apps` user.** README admin steps use `sudo -u apps` and `/home/apps/stacks`. Those steps no longer work.

**Done when**
- G1-G7 seen failing first, then pass. R1-R6 pass. Verify passes (Docker on homeserver, and CI).
- C1-C5 output is in the PR body, including the dev run with a Qwen AI move with `outcome = 'ok'`.
- The PR body carries the C7 list and says: merge only after the admin confirms it. `deploy-watch` deploys `main` once CI is green, and nothing before merge uses `llm-phonetic-chess`, so an early merge fails the deploy.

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
- Backend comment, line 70 ("The only service on the shared llm network"): becomes "The only service on `llm-phonetic-chess`: it calls the LLM there."
- Effect: other client stacks can no longer reach `backend:5001`. Only our stack and the LLM container share a network with it.

### 2. Key (`compose.yaml`, `llm.py`)

Checked: `env_file: .env` already gives the backend the whole stack `.env`. `llm.py:17` reads `LLM_API_KEY` (placeholder `not-needed` when unset or empty). `llm.py:43` passes it as `api_key=` to `OpenAI(...)`. The SDK sends it as `Authorization: Bearer <key>`, the header `--api-key-file` checks. R6 confirms this with the real SDK. So no code change.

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
  - Dev run: lines 102-103 and the line-106 `cp` comment name both `DB_PASSWORD` and `LLM_API_KEY` (a copy of `.env.example` fails `up` until the key is set, by design). Lines 112 and 116: "apps stack" becomes "deployed stack". Line 114: `llm` becomes `llm-phonetic-chess`.
  - Applying a schema change, line 139: "the apps database" becomes "the deployed stack's database".
  - Environment Variables: lines 195-196 (wrapped "apps / stack") say "deployed stack". Lines 198-199: `LLM_API_KEY` is required, and `up` refuses to start without it.
  - Deployment, lines 209-210: "run by root through `sudo deploy-app`, from `/srv/stacks/phonetic-chess`".
  - One-time setup, rewritten, with no `sudo -u apps` and no `/home/apps`. The intro at lines 230-231 changes: steps 1-3 prepare the server and can run before a merge; step 4 deploys `origin/main`, so it runs after. Then a list of what the server runbook (the admin account) must already have done: the internal network `llm-phonetic-chess` with the LLM container on it as `llm`; this app's key in llama-server's key file; `/srv/stacks` exists, root-owned, mode 700; `/data/clients` root-owned. No runbook commands are written here. Then the steps:
    1. `sudo git clone ... /srv/stacks/phonetic-chess`, then `sudo chmod 700` it. `deploy-app` checks out commits there as root: nobody edits or commits in it.
    2. If `.env` is missing: `sudo install -m 600 .env.example .env` in that folder (full paths in the README). Then `sudoedit` it. A fresh install makes a new `DB_PASSWORD` (`openssl rand -hex 24`). If a stack ever ran under the old apps user, its `pg` needs that stack's old `DB_PASSWORD`, unchanged (Postgres set it at init and ignores later changes): if the old stack folder's `.env` still exists, the admin copies its `DB_PASSWORD`. If it is lost and `pg` holds data, stop and ask the owner. Add the app's `LLM_API_KEY`. Then `sudo chmod 600` again. (No `/home/apps` path and no backticked `apps`: G5 bans both.)
    3. Data folder. If `/data/clients/phonetic-chess/pg` is missing: `sudo install -d /data/clients/phonetic-chess/pg` (root-owned, empty, nothing migrated). If it exists, leave it: never delete, re-init or `chown -R` it. If the first `up` logs a permission error on the data dir, stop and ask the owner.
    4. Port check and deploy, as today.
    5. `projects.conf`, as today. Skip if already listed.
    6. Tunnel, as today.
    7. Checklist. Line 270 says "The deployed stack is the first to use `llm-phonetic-chess`". Then `sudo docker compose -f /srv/stacks/phonetic-chess/compose.yaml ps -a`, and one AI move with a chat line, which proves the network, the alias and the key at once.

    A step whose result already exists is skipped. No README command runs `docker compose config`: with the real `.env` it would print secrets.
  - Cost & Abuse, lines 292-295: drop the "shared `llm` network" and name-clash text. Say instead: only the LLM container shares a network with the backend.
- `docs/architecture.md`: line 45 ("apps stack"); line 72 becomes "over its own internal network `llm-phonetic-chess`, where the LLM answers as `llm`"; lines 487-489, the key (required in stacks; the placeholder only outside Docker); lines 517-518, Deployment (root, `/srv/stacks`); lines 534-536, the network paragraph; lines 538-540, the dev run (no external network; dev's key in the root `.env`).
- `docs/project.md`:
  - Commands: line 58 says "deployed stack", and the dev-run comment needs `DB_PASSWORD` and `LLM_API_KEY`.
  - Stack, line 117: root, `/srv/stacks/phonetic-chess`, mode 700; the `.env` holds `DB_PASSWORD` and `LLM_API_KEY`.
  - Databases, line 99: "deployed stack", folder root-owned.
  - Invariants: as in Rule changes.
  - Models and Skills tables are not touched.
- `docs/gotchas.md`: the entry becomes `network llm-phonetic-chess declared as external, but could not be found`, same fix. One new line: `up` or `down` fails with `set LLM_API_KEY in .env` → add dev's key to the root `.env` (`:?` is checked on every compose command, and today's dev `.env` files lack it).
- `backend/tests/test_compose_files.py` docstring: "deployed stack", and describes the new network.
- `BACKLOG.md`, "Found while working": a startup check that the key works (Out of scope).
- `handoff.md`: rewritten whole. Drop the backlog line "other containers on the shared `llm` network can reach `backend:5001`".

## Invariants this keeps

One published port, on `127.0.0.1:8090` (dev: 8091). db/migrate/backend publish nothing. Limits on every service. db data under `/data/clients/phonetic-chess/`, backup labels, `${DB_PASSWORD:?}` 3 times. `migrate` runs in one transaction. One gunicorn worker. Secrets never logged or sent to the frontend: `LLM_API_KEY` stays out of the frontend block, the frontend source and every log call (R4), and a 401 stores no key in `error_detail` (R6). Missing values stay null. `LLM_MAX_RETRIES` ≤ 3. Every move legal, AI fallback unchanged. The test suite touches only the throwaway database. Public repo: no IP beyond the allowed ones, no key, no admin name, no alias (R2, C5).

## Rule changes (stop and ask)

Approved by the user 2026-12-25, as written (Q1). All in `docs/project.md` Invariants. Each tag is "(Rewritten 2026-12-25, `plans/per-app-llm-network.md`.)".

1. **Network.** Old: "... Besides its own stack, only containers on the shared `llm` Docker network can reach `backend:5001`, by the template's design; `backend` is the only service on that network." New: "... `backend` is the only service on the external network `llm-phonetic-chess`, which the server makes internal and for this app alone, with the LLM container on it as `llm`. No service joins a network named `llm`. Besides its own stack, only the LLM container shares a network with `backend`." The first three sentences stay word for word.
2. **Template.** Old: "`compose.yaml` (the apps stack) follows ... and the DB password comes only from `.env`." New: "`compose.yaml` (the deployed stack) follows ... the DB password and the LLM key (`LLM_API_KEY`) come only from `.env`, and `up` refuses to start if either is missing (`${VAR:?}`)." The rest stays word for word.
3. **Public repo.** Old clause: "The service user `apps` and its paths may appear." New clause: "The stack folder `/srv/stacks/phonetic-chess`, the data folder `/data/clients/phonetic-chess/` and the network name `llm-phonetic-chess` may appear." The rest stays word for word.
4. **Security, no text change.** The LLM call now carries a real per-app key in the `Authorization` header, and a missing key stops the stack. The secrets invariant already covers `LLM_API_KEY`.

## Gates

All backend pytest, fast tier, unit, no YAML library. G1-G4 use the text rules of `test_compose_files.py`: `#` lines are dropped first, then the file is sliced. G5-G7 read raw text, and each regex runs over the whole file, so `\s+` spans a line break (README 195-196 wraps "apps / stack", 270-271 wraps "`llm` / network"). Each fails on today's files.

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
  - `_nested(be, "environment", "LLM_API_KEY: ${LLM_API_KEY:?set LLM_API_KEY in .env}")`, and the backend block has exactly 1 such line.
  - `${LLM_API_KEY:?` appears exactly 1 time in `compose.yaml`.
  - db, migrate and frontend each have 0 `LLM_API_KEY`.
  - `compose.dev.yaml` has 0 `LLM_API_KEY`.
  - G3 checks text only. C2 is the only proof that `up` really refuses.
- **G4** `test_secrets_stay_server_side.py::test_g7_env_example_holds_no_value`: the uncommented, non-blank lines of `.env.example` are exactly `["DB_PASSWORD=", "LLM_API_KEY="]`. Tightened from 1 required line to 2, and still no value.
- **G5** new `backend/tests/test_no_apps_user.py`, raw text.
  - Files (9): `compose.yaml`, `compose.dev.yaml`, `.env.example`, `README.md`, `docs/project.md`, `docs/architecture.md`, `docs/gotchas.md`, `backend/controller_operations/llm.py`, `backend/tests/test_compose_files.py`.
  - Case-insensitive, 0 matches for each of: `/home/apps`, `-[ugo]\s+apps\b`, `apps\s+stack`, `apps\s+database`, `` `apps` ``, `checks\s+no\s+key`. The last one catches the stale "checks no key" text, which today sits in `llm.py:15`, `.env.example:25`, README 198 and `docs/architecture.md:489` (wrapped).
  - `compose.yaml` and `README.md` each hold `/srv/stacks/phonetic-chess` at least 1 time.
  - Today `README.md` alone has 5 `/home/apps` (lines 210, 236, 241, 242, 278).
- **G6** same file, raw text, the same 9 files, case-sensitive.
  - 0 matches of each of: `` `llm`\s+(Docker\s+)?network``, `\bllm\s+(Docker\s+)?network`, `network\s+llm\b(?!-)`. The new name has `-` after `llm`, so it is not hit.
  - `docs/gotchas.md` holds `network llm-phonetic-chess declared as external` exactly 1 time.
  - Today: `compose.yaml:70` ("shared llm network") and README 114 ("external `llm` network").
- **G7** same file, the approved rule text in `docs/project.md`, `## Invariants` slice. Each anchor starts exactly 1 line:
  - "- `compose.yaml` publishes only the frontend": the line holds `llm-phonetic-chess`.
  - "- `compose.yaml` (the ": the line holds `LLM_API_KEY` and `${VAR:?}`.
  - "- The repo is public.": the line holds `/srv/stacks/phonetic-chess` and `llm-phonetic-chess`.
  - Today none of the three holds those strings.
  - G7 checks only that the new text is there. G5 and G6 on `docs/project.md` check that the old clauses are gone (rule 1 by G6's first pattern, rule 2 by `apps\s+stack`, rule 3 by `` `apps` ``). So `docs/project.md` stays in the G5 and G6 file list.

Regression (pass before and after; not failing-first):
- **R1** `test_g4_dev_override`: unchanged, plus `compose.dev.yaml` has 0 `llm-phonetic-chess`. The override keeps `networks: !reset {}` (1 line) and `networks: !override [default]` (1). This tests text only: C1 alone proves the merge drops `llm-phonetic-chess`.
- **R2** `test_public_repo.py` stays green, run after `handoff.md` is rewritten. It encodes no `apps` allowance (grep: no `apps`, `srv` or `llm`), so rule change 3 needs no test change.
- **R3** `test_llm_provider.py` G1 cases unchanged: unset or empty key gives the placeholder, and `K_SENTINEL` reaches the client.
- **R4** `test_secrets_stay_server_side.py`: `llm.py` has exactly 2 lines with `LLM_API_KEY` and 1 `api_key=LLM_API_KEY`. The frontend block has 0.
- **R5** The other `test_g3_*` tests unchanged: 4 services with limits, 1 port, db template, `${DB_PASSWORD:?` ×3, `networks:` counts `{db:0, migrate:0, backend:1, frontend:0}`.
- **R6** `test_llm_provider.py`, the key on a 401. `_pick_move_from_messages` gets `client=` a real `OpenAI(api_key="K_SENTINEL", max_retries=0, http_client=...)` whose transport answers 401 with a llama-server-style body that names no key, and a `log` fake that records each `add_attempt` and has `finish()` (`llm.py:353` calls it in the except block). Assert: the transport saw exactly 1 request, carrying `Authorization: Bearer K_SENTINEL`; exactly 1 `add_attempt`, with outcome `transport` and `status_code == 401`; `TimeoutError` is raised; `K_SENTINEL` is in no `error_detail` and not in the `TimeoutError` text. The test picks the body, so the sentinel check guards only against the SDK echoing the key. The transport is `httpx.MockTransport(handler)`. `httpx` 0.29.0 comes only through `openai` 1.109.1 (not in `requirements.txt`); `openai/_client.py:315-320` `auth_headers` returns `{"Authorization": f"Bearer {api_key}"}`. No requirements change: if one is needed, stop and ask. It passes today (the key path does not change), so it is a regression check, not a gate.

## Checks (not pytest; output in the PR body)

- **C1** As `dev`, with scratch values on the command line (`DB_PASSWORD=x LLM_API_KEY=x docker compose ... config --format json`).
  - Dev merge: 1 port (`127.0.0.1:8091`), no external network, no `llm-phonetic-chess`.
  - `compose.yaml` alone: `llm-phonetic-chess` is external, the backend is on `[default, llm-phonetic-chess]`, and the published ports are exactly `127.0.0.1:8090`. (`dev` cannot run `deploy-app`, so its port check is not claimed.)
  - Only extracted facts go in the PR, never the config. `config` inlines `env_file`, so C1 and C2 run while the root `.env` holds only scratch values (`x`), before dev's real key goes in for C4. This worktree has no root `.env` today (gitignored, fresh worktree), so C1/C2 write a scratch one here. The main checkout's `.env` is never touched. For C4 the worktree `.env` then gets dev's real key and a `DB_PASSWORD` that matches the dev volume in use. The output is piped straight into `grep -o` / `grep -c` for the named facts (`"host_ip"`, `"published"`, `"external"`, `llm-phonetic-chess`), so only counts and those fields print. `config` never runs with a real `.env`.
- **C2** Missing key fails loudly. Run `config` on `compose.yaml` with the root `.env` holding only `DB_PASSWORD=x` and `LLM_API_KEY` unset in the shell. Expect a non-zero exit and an error that names `LLM_API_KEY`. Paste that line.
- **C3** Does the shared LLM check keys yet? Run `curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8080/v1/chat/completions`, with no key. The body is empty, so nothing is generated. 401 means keys are checked. Any other code means not yet. On 2026-12-25 it gave 400 (A7); run it again at build time.
- **C4** Dev run, the dev-first evidence. Same volume rules as `plans/homeserver-qwen.md` C2: paste `docker volume ls`, and run `down -v` only on this branch's own volumes.
  - `up -d --build` on 8091.
  - `docker compose ... exec backend python -c` prints only `llm._client.api_key != 'not-needed'` → True.
  - Play one single-player game with 1 human and 1 AI move. The AI ply's `llm_calls` row has `outcome = 'ok'` and `chosen_uci = moves.uci`. The move is legal on `pre_move_fen`. `ai_line` or `tone_summary` is non-NULL.
  - Then `down`.
  - If C3 was not 401: the PR says the shared LLM did not check keys at test time. Then the dev run proves only that the key reaches the backend, not that llama-server accepts it. If the admin had not yet issued dev's key, a throwaway non-secret value stood in.
  - The PR also says the dev run drops the network, so `llm-phonetic-chess` is first used by the first deploy (README step 7).
  - If C3 was 401 and dev has no key: stop and ask.
- **C5** Privacy grep of the diff, as in `plans/homeserver-qwen.md` C3: IPv4, private-network words, key patterns, and `PRIVACY_EXTRA_NEEDLES`. Counts only.
- **C6** Dropped in round 1: R6 checks the `Authorization` header with the real SDK, in CI.
- **C7** Pre-merge list, done by the admin account, not by agents. The PR body carries it as a checklist; the admin answers yes or no, and prints no secret.
  - `llm-phonetic-chess` exists, is internal, and the LLM container is on it as `llm`.
  - This app's key is in llama-server's key file, and `/srv/stacks/phonetic-chess/.env` has a non-empty `LLM_API_KEY` (checked by a count, never by printing the line or running `config`).
  - `/data/clients/phonetic-chess/pg` is new and empty. Or, for an existing one: its owner and mode are printed (`sudo ls -ln`) and the admin accepts them (A4), and the old stack's `DB_PASSWORD` is carried into `/srv/stacks/phonetic-chess/.env`.
  - `deploy-app` and the server template accept a compose file with an external `llm-phonetic-chess` network (A2).

## Assumptions

- A1 The LLM stays reachable from dev at `127.0.0.1:8080` and `10.0.2.2:8080`, as the server's dev rules say today. The server change touches only container networks.
- A2 The server's template (`~/templates/client-compose.yaml`, still the old `llm` shape today) will move to `llm-<name>`. If its shape differs from this plan, stop and ask: rule change 2 says `compose.yaml` follows the template, so a mismatch would make that invariant false. C7 asks the admin.
- A3 "apps stack" in prose becomes "deployed stack". Only text in files this plan already edits changes. The `apps` fixture name in `test_compose_files.py` stays: it is an identifier, and renaming it is churn.
- A4 Unverified: on rootful Docker the postgres entrypoint runs as root and takes ownership of `pg`, so a new root-owned `pg` works. Most likely no `pg` exists: the user said the `apps` user "runs nothing today", and the handoff shows the one-time setup was written for after PR #11 merged. For a `pg` left by the old `apps` stack, the admin confirms it before merge (C7). The README never deletes, re-inits or `chown -R`s it.
- A5 llama-server's 401 body names no key, so `error_detail` in `llm_call_attempts` holds no secret. R6 covers the SDK side with a stand-in body; the real body stays an assumption, stated in the PR.
- A6 The `llm.py` change is comments only. No behavior changes.
- A7 On 2026-12-25 the shared LLM did not check keys yet: a POST of `{}` with no key gave 400, not 401. So C4 may prove only that the key reaches the backend.

## Out of scope

- A startup check that the key works. A wrong (not missing) key still makes AI moves fall back. Only README step 7 catches it. → `BACKLOG.md`.
- Server runbook work: the network, `internal`, the alias, key files, `/srv/stacks`, the template. The C7 checks are the admin's.
- Rate limiting and open CORS, unchanged.
- `docs/project.md` Models and Skills tables (another open PR).
- `plans/` history that names `apps`.

## Open questions

None.

Answered:
- Q1 Rule changes 1-3 as written in Rule changes. Approved by the user 2026-12-25.
- Q2 A per-app key, and `up` refuses to start when it is missing. Approved by the user 2026-12-25.
- Q3 Dev's own separate key, in the gitignored repo-root `.env`. Approved by the user 2026-12-25.

## Order of work

1. Q1-Q3 are approved. Nothing to wait for.
2. Write G1-G7 and R6. Run G1-G7 and show each failing for missing behavior. Commit them alone.
3. Edit `compose.yaml` (network, key, both comments), the `compose.dev.yaml` header, `.env.example`, the `llm.py` comments and the `test_compose_files.py` docstring.
4. Edit the docs: README, `docs/architecture.md`, `docs/gotchas.md`, `docs/project.md` (the approved rule text) and `BACKLOG.md`.
5. Run Verify in Docker, with `PRIVACY_EXTRA_NEEDLES` on the command line. Then C1 and C2 (scratch root `.env`), C3, C5. Then put dev's real key in the root `.env` and do the C4 dev run.
6. Rewrite `handoff.md`. Push, then open the PR with the gates, checks, decisions, assumptions, open items and the C7 list.

## Review round 1

Three graders (invariants, gates, scope), cross-checked. Findings copied as written; `SAME AS` marks show duplicates, kept where first raised.

### invariants

Not checked: the installed `openai` SDK (no host venv; C6 covers it in Docker), `~/templates/client-compose.yaml`, the real server state (network, key file, `/srv/stacks`, owner of `/data/clients/phonetic-chess/pg`).

1. medium - Design 2 / A5, invariant "Secrets never logged or returned". `llm.py` lines 351, 361 and 380 store `f"{type(e).__name__}: {e}"` in `llm_call_attempts.error_detail`, and line 354 re-raises `TimeoutError(str(e))`. With a real key, a 401 now flows through this path. A5 assumes llama-server's 401 body holds no key. No gate covers it. Fix: add a unit test in `test_llm_provider.py`: a fake client raises a 401 `APIStatusError` with `LLM_API_KEY=K_SENTINEL`; assert `K_SENTINEL` is in no attempt row's `error_detail` and not in the `TimeoutError` text. State the server-body part as an assumption in the PR.

2. medium - Design 1, Checks C4 and "Order of work", dev-first and first-deploy risk. The dev run drops `llm-phonetic-chess`, so nothing before merge exercises the network, the `llm` alias or the key against llama-server. `deploy-watch` deploys `main` once CI is green, so the first real test is a production deploy. The plan never says the merge must wait for the server runbook (network, key in `/srv/stacks/phonetic-chess/.env`). Fix: in "Done when" and the PR body, say the merge waits for the admin to confirm the runbook. Add a pre-merge check run by the admin account (for example `docker compose config` as root with the real `.env`, reporting only an extracted fact).

3. medium - A4 and README step 3, data loss. "Existing data stays" rests on an unverified claim that the postgres entrypoint takes over `pg` on rootful Docker. The old folder was written under the `apps` user; its owner is unknown to the plan. Fix: make "existing `pg` folder is usable by rootful postgres" a runbook precondition the admin confirms (for example `sudo ls -ln`). Add a README step 3 line: if the first `up` shows a permission error on the data dir, stop and ask. Step 3 must never recreate or `chown -R` existing data.

4. low - Gate G6 and `compose.yaml:70`. The comment "The only service on the shared llm network" is not in Design 1's edit list, and both G6 patterns miss it (they need a backtick or `network` before `llm`). Fix: list the comment edit in Design 1 and add G6 pattern `\bllm\s+(Docker\s+)?network`. SAME AS gates #2.

5. low - Rule changes 1-3 versus G5/G6. The gates need the new `docs/project.md` text, but nothing says what happens if the user declines one rule change: G5/G6 could never pass and "never relax a gate" blocks the work. Fix: add to Order step 1: a declined rule change means re-planning the gates, not editing them mid-build.

6. low - Invariant "no documented command prints compose config with secrets filled in". C1 and C2 run `docker compose config` with scratch values, which is safe, but the plan does not say `config` is never run with the real stack `.env` in anything the repo documents. Fix: one sentence in C1, and no `config` command in README.

Cross-check with the other lenses:

7. medium - Rule changes 1-3 have no positive gate (from gates #4, which I agree with and which is an invariant gap). G5/G6 only forbid old text, so the build could delete the old Invariants wording and write none of the new. The invariants "backend is the only service on `llm-phonetic-chess`", "DB password and LLM key only from `.env`, `up` refuses without either" and the public-repo clause would then be ungated. Fix: as gates #4: assert in `docs/project.md` that `llm-phonetic-chess`, `LLM_API_KEY` in the template-rule line, and `/srv/stacks/phonetic-chess` in the public-repo line each appear at least once.

8. low - G5 raw `apps stack` count can miss a line-wrapped phrase (gates #1: README 195-196). I did not check those README lines myself. If true, the stale prose passes with gates green. Fix: use `apps\s+stack` and list that bullet in the README edit.

SAME AS gates #6 (G5 "exactly 1" `/srv/stacks/phonetic-chess` in `compose.yaml` is brittle) - I noted it in review and agree: use "at least 1".

Scope lens cross-check:

SAME AS scope #2 and #11 for my #3 (existing `pg` data). SAME AS scope #12 for my #2 (merge waits for the runbook). SAME AS scope #9 for my #4. SAME AS scope #5 for my #8 (README 195-196 wrap; scope also lists README 112, 116 and 139).

My #7 stands, narrowed after scope's dispute: I accept that G5/G6 should not grow. The invariants rewrite is a Stop-and-ask item, and "invariant with no gate" is the check this lens exists for. Smallest fix: one short test, 3 asserts on `docs/project.md` (`llm-phonetic-chess` at least 1; `LLM_API_KEY` at least 1; `/srv/stacks/phonetic-chess` at least 1). No extra prose gates over README or architecture. Scope #4 (trim G5/G6 to config and code files) does not conflict with this.

9. low - Scope #8 and #1 agree with a gap I did not list: README step 2 (`sudoedit` of a file that does not exist) and the dev-run line 106 must name `LLM_API_KEY`. Without that, the required-key invariant leaves a dev run failing with no doc pointer. Fix: as scope #1 and #8.

### gates

1. medium - G5, `apps stack` count. G5 counts the raw string `apps stack`. README lines 195-196 read "in the apps" then a newline then "stack", so G5 cannot see it. The plan's README edit list also never names that Environment Variables line. Fix: match `apps\s+stack` and add that bullet to the README edit list.

2. medium - G6, leftover `llm network` text. Both regexes need a backtick before `llm` or the word `network` before `llm`. The comment at `compose.yaml:70` ("the shared llm network", no backticks) matches neither. The plan's Design 1 never lists that comment, so a stale comment would ship with all gates green. Fix: add a third G6 pattern `\bllm\s+(Docker\s+)?network`. The new name has `-` after `llm`, so it is not hit. Also list the line-70 comment in Design 1.

3. low - G5 count. The plan says "README alone has 6 `/home/apps`". The real count is 5 (lines 210, 236, 241, 242, 278). Fix: say 5.

4. medium - Rule changes 1-3 in `docs/project.md` have no positive gate. G5 and G6 only forbid old text, so the build could delete the old text and add none. Fix: assert `llm-phonetic-chess` at least 1 time in `docs/project.md`, `${VAR:?}` or `LLM_API_KEY` in the template-rule line, and `/srv/stacks/phonetic-chess` in the public-repo line. Each fails today.

5. low - G5/G6 file list omits `backend/tests/test_compose_files.py`. Its docstring says "the apps stack" and "only the backend joins `llm`". A3 and Design 4 promise a docstring update that nothing checks. Fix: add that file to the list, or drop the promise.

6. low - G5, "exactly 1" `/srv/stacks/phonetic-chess` in `compose.yaml`. It reads raw text, so a second mention in a comment breaks it. Fix: use "at least 1".

7. low - G3 gates the key only by text shape. C2 is the only behavioral proof of `:?`, and C2 is PR evidence, not a test. Fix: in G3 use `_nested(be, "environment", "LLM_API_KEY: ${LLM_API_KEY:?")`. State in the plan that C2 is the only behavioral proof.

8. low - R1 and the dev merge. Only the text lines `networks: !reset {}` and `networks: !override [default]` are tested. C1 alone proves the merge drops `llm-phonetic-chess`. Fix: say so in the plan.

9. low - G4 and `.env.example`. A live empty `LLM_API_KEY=` makes `cp .env.example .env` then `up` fail by design. The `:?` form also rejects an empty value, which is correct. Keep the README Dev run step that says to fill it in. (G1, G2 and G4 do fail on today's files for missing behavior. R3 and R4 match the real tests.)

Cross-check with the other lenses:

10. low - G5 banned strings miss `apps database` (README line 139: "the apps database"). It passes G5 and stays stale. Fix: add `apps\s+database` to G5. SAME AS scope #5.

11. medium - Invariants #1 (secret in `error_detail` on a 401) is a real gate gap for the secrets invariant. No gate puts `K_SENTINEL` through the failure path, and R3/R4 only cover where the key is read. I did not check this. Agree with its fix, a unit test in `test_llm_provider.py`.

SAME AS invariants #4 (gates #2), invariants #8 (gates #1), invariants #7 (gates #4), scope #9 (gates #2), scope #10 (gates #3).

DISPUTE scope #4 (in part): the 3 asserts on `docs/project.md` from my #4 are small, and the Invariants are what the plan changes under stop-and-ask, so they need a gate. Agree G5/G6 could shrink: keep config and code files, and fold G6 into G5's file. Scope #4's own point that README and docs wording can be left to review is fine, but then `apps\s+stack` (my #1) should apply only to the gated files. Scope also asks to drop README from G5. That would remove the only gate that fails today on the README `/home/apps` steps, so keep `README.md` in G5.

DISPUTE invariants #5 (in part): "a declined rule change means re-planning" is already the rule in AGENTS.md (a gate that cannot pass is a plan defect: fix the plan, re-grade). It needs no plan text.

Not mine to judge: invariants #2, #3, #6, scope #1-3, #6-#8, #11, #12 are not about gates.

### scope

1. medium - Design 4, README One-time setup step 2. `sudoedit` cannot "write `.env` from `.env.example`": the file does not exist yet, so the admin starts from an empty editor. Fix: add `sudo cp /srv/stacks/phonetic-chess/.env.example /srv/stacks/phonetic-chess/.env` before `sudoedit`, then `chmod 600`. The mode-700 folder keeps it private until the chmod.

2. medium - Design 4, README step 3 and A4. "Existing data stays" under root and rootful Docker is unproven. A `pg` folder written by the old rootless `apps` stack holds sub-uid files. A4 argues the entrypoint `chown -R` fixes that, but no step checks it, and "skip if it exists" hides the case. Fix: say that on a fresh install `pg` is empty and nothing is migrated. Leave a folder left by the old `apps` stack to the admin. Drop the "existing data stays" claim, or put it behind a check.

3. medium - Design 4, README step 1. `sudo git clone ... /srv/stacks/phonetic-chess` assumes `/srv/stacks` exists. The prerequisites list says only "root-owned". Fix: add "`/srv/stacks` exists, mode 700" to the prerequisites, or `sudo install -d -m 700 /srv/stacks` in step 1. Also say that `deploy-app` checks out commits as root in this clone, so nobody edits or commits there.

4. low - Gates G5 and G6, size. Two new prose-grep test files over 8 files is more than the task needs. `docs/project.md` says docs are checked by review, not by a gate. G1-G4 already prove the behavior. Fix: keep G5 for the config and code files only (`compose.yaml`, `compose.dev.yaml`, `.env.example`, `llm.py`). Fold G6 into the same file, or leave README and docs wording to review. (Gates #4 asks for more gates on docs: that pulls the other way. Choose one: gate the docs or review them.)

5. low - Design 4 and A3, README prose not listed. README still says "the apps stack" at lines 112, 116 and 195-196, and "the apps database" at line 139. Line 139 passes G5 and stays stale. Fix: list README lines 112, 116, 139 and 195-196 in Design 4, and add `apps database` to the G5 banned strings. SAME AS gates #1 for the 195-196 part.

6. low - Out of scope and Order of work. The plan sends "a wrong key still falls back" to `BACKLOG.md`, but `BACKLOG.md` is in neither the file list nor the order of work. Fix: add `BACKLOG.md` to step 4.

7. low - Rule change 3 and `test_public_repo.py`. The plan widens the public-repo allowlist in prose only. It does not say whether `test_public_repo.py` encodes the `apps` allowance. Grep showed no `apps` match there, so likely nothing to change. Fix: say so in the plan, so R2 is not a guess.

8. low - Design 4, README line 106. The dev-run block says only "then set DB_PASSWORD". A copy of the new `.env.example` fails `up` by design until `LLM_API_KEY` is set. Fix: name `LLM_API_KEY` on that exact line. The plan lists the dev-run change but not this line. Gates #9 reaches the same point.

Added after reading the other lenses:

9. low - Design 1, `compose.yaml` line 70 comment ("the shared llm network"). Design 1 lists only the header comment, so a stale comment can ship. SAME AS gates #2 (the part about listing it). Fix: list line 70 in Design 1.

10. low - G5 count. SAME AS gates #3: README holds 5 `/home/apps`, not 6 (lines 210, 236, 241, 242, 278). I counted the same five.

11. medium - SAME AS invariants #3 for my #2 (existing `pg` data under rootful Docker). Add from invariants: step 3 must never recreate or `chown -R` existing data, and a permission error on first `up` means stop and ask.

12. medium - Order of work, merge timing. From invariants #2: `deploy-watch` deploys `main` once CI is green, and the dev run never uses `llm-phonetic-chess`. A merge before the server runbook is done fails the deploy at the network. Fix: state in "Done when" that the merge waits for the admin to confirm the runbook. I agree this is a real gap I missed.

DISPUTE invariants #7 and gates #4 (in part): they ask for more positive prose gates on `docs/project.md`. That grows scope against my #4. Rule changes need the user's approval, and the PR review checks the text. If the user wants a gate, one short test (3 asserts on `docs/project.md`) is enough, not G5/G6 widened.

Withdrawn: my earlier dispute of gates #6. I agree "at least 1" for `/srv/stacks/phonetic-chess` in `compose.yaml` (invariants agrees too).

Checked, no finding: no change to Models or Skills tables, `AGENTS.md` or `.github/workflows/ci.yml`. A grep of `.github`, `.claude`, `backend/Dockerfile`, `backend/scripts` and frontend config found no reference to `apps`, `/home/apps` or the shared `llm` network. Server-side work stays out of the repo. The invariants file was still a placeholder when I read it, so nothing from that lens is cross-checked yet.

## Decisions round 1

Recorded first: the user approved Q1-Q3 on 2026-12-25 (rule changes 1-3 as written; the per-app key with `up` refusing when it is missing; dev's own key in the gitignored root `.env`). Open questions now lists them as answered. Also recorded: on 2026-12-25 a keyless POST of `{}` gave 400, not 401 (A7, C3).

Disputes. Scope #4 against gates #4 and invariants #7: gates wins. The Invariants rewrite is the stop-and-ask part of this plan, and G7 is 3 line asserts. README stays in G5, because its admin commands are broken steps, not wording. Gates against invariants #5: gates wins, since AGENTS.md already covers a gate that cannot pass. Invariants #2 (admin runs `config`) against invariants #6 (never `config` with the real `.env`): #6 wins, so C7 uses yes/no and counts.

- invariants 1: **Applied another way.** New R6, not a gate: it passes today, since the key path does not change. It drives the real SDK through `httpx.MockTransport` with a 401, checks no `K_SENTINEL` in `error_detail` or the `TimeoutError` text, and checks the `Authorization` header. That replaces C6. Checked `llm.py` 346-354: `str(e)` goes into both.
- invariants 2: **Applied another way.** Done when and C7: the merge waits for the admin's pre-merge list. Counts and yes/no only, no `config` run (see disputes).
- invariants 3: **Applied.** README step 3 makes `pg` only if missing, and never deletes, re-inits or `chown -R`s it. A permission error means stop and ask. A4 is marked unverified and checked in C7. Not a stop-and-ask: no data is deleted or rewritten.
- invariants 4: **Applied.** Checked `compose.yaml:70`. Design 1 lists the comment, and G6 adds `\bllm\s+(Docker\s+)?network` (case-sensitive).
- invariants 5: **Rejected.** AGENTS.md already says a gate that cannot pass is a plan defect, and Q1 is now approved.
- invariants 6: **Applied.** C1 says `config` runs only with a scratch root `.env`, with its output piped into an extractor. Design 4 says no README command runs `config`.
- invariants 7: **Applied.** New G7: 3 anchored Invariants lines in `docs/project.md`. Checked that each anchor starts exactly 1 line today and none holds the new strings.
- invariants 8: **Applied.** Checked README 195-196 ("in the apps" / "stack"). G5 uses `apps\s+stack` over the whole file text. Design 4 lists that bullet.
- invariants 9: **Applied.** See scope 1 and 8.
- gates 1: **Applied.** Same as invariants 8.
- gates 2: **Applied.** Same as invariants 4. Also README 270-271 wraps "`llm`" / "network", so G5-G7 run regexes over the whole file.
- gates 3: **Applied.** Counted 5 `/home/apps` lines in README (210, 236, 241, 242, 278).
- gates 4: **Applied.** Same as invariants 7, with per-line anchors instead of file counts.
- gates 5: **Applied.** `backend/tests/test_compose_files.py` added to the G5/G6 file list. Its docstring says "the apps stack" today.
- gates 6: **Applied.** `/srv/stacks/phonetic-chess` is now "at least 1" in `compose.yaml`.
- gates 7: **Applied.** G3 uses `_nested(be, "environment", ...)` and says C2 is the only behavioral proof.
- gates 8: **Applied.** R1 says only C1 proves the merge drops the network.
- gates 9: **Applied.** No new text beyond scope 8: the README dev-run line names `LLM_API_KEY`.
- gates 10: **Applied.** Checked README 139. G5 bans `apps\s+database`.
- gates 11: **Applied another way.** Same as invariants 1 (R6).
- scope 1: **Applied another way.** `sudo install -m 600 .env.example .env` when `.env` is missing, so it is never readable, then `sudoedit`, then `chmod 600` again.
- scope 2: **Applied.** Same as invariants 3. "Existing data stays" is dropped as a claim.
- scope 3: **Applied.** The prerequisites name `/srv/stacks` (exists, root, 700), since the runbook owns it. Step 1 says `deploy-app` checks out commits there as root, so nobody edits or commits in it.
- scope 4: **Rejected.** See disputes. G6 already lives in G5's file.
- scope 5: **Applied.** Checked README 112, 116, 139, 195-196 and also 270. Design 4 lists each. G5 bans `apps\s+database`.
- scope 6: **Applied.** `BACKLOG.md` added to Design 4 and Order step 4.
- scope 7: **Applied.** Grep of `test_public_repo.py` for `apps`, `srv`, `llm`: no match. R2 says so.
- scope 8: **Applied.** Checked README 106. Design 4 names lines 102-103 and 106.
- scope 9: **Applied.** Same as invariants 4.
- scope 10: **Applied.** Same as gates 3.
- scope 11: **Applied.** Same as invariants 3.
- scope 12: **Applied.** Same as invariants 2.

## Review round 2

Three fresh graders on the round 1 changes, cross-checked. Findings copied as written.

### invariants

Round 1 fixes checked against the real files: all landed in the plan body. Rule-change "Old" quotes match `docs/project.md` (3 anchors start 1 line each; the `apps` clause is present). README, architecture, gotchas, `compose.dev.yaml`, `.env.example` and `llm.py` "apps stack" / `llm` network text is all covered by Design plus G5/G6. R4 holds if the new `llm.py` comment avoids the key name (the plan says so). `test_public_repo.py` has no `apps`, `srv` or `llm` rule.

1. medium - README step 2, C7 and A4, the old `DB_PASSWORD`. Step 2 says: if the stack ran before, keep the old `DB_PASSWORD`. The old `.env` sat in `/home/apps/stacks/phonetic-chess`, and the plan says the `apps` user is gone. Nothing says where the old value comes from. If `pg` has data and the password is lost, a new `.env` password makes `migrate` fail and the stack never starts. The rule is to never re-init `pg`. The plan makes this the owner's call without saying so. Fix: add a C7 line: the admin has carried the old `.env` password into `/srv/stacks/phonetic-chess/.env`, or confirmed `pg` is new and empty. In step 2, say that if the old value is lost and `pg` is not empty, stop and ask.

2. low - Design 2 / `docs/gotchas.md`. `:?` also makes `docker compose down` (and `up`) fail when the root `.env` lacks `LLM_API_KEY`. Every existing dev `.env` lacks it today, and `project.md` Commands lists `down`. The plan only edits the old `llm` gotcha entry. Fix: add one gotcha line: "`down`/`up` says `set LLM_API_KEY in .env` -> add dev's key to the root `.env`".

3. low - A2 against Rule change 2. Rule change 2 says `compose.yaml` follows `~/templates/client-compose.yaml`. A2 says that if the template differs, the plan's names win. The invariant would then be false in a way no gate sees. Fix: in A2, say that a template shape that differs is a stop-and-ask, or that the PR rewords the invariant. One sentence.

Cross-check with the other lenses:

SAME AS scope #2 for my #1 (lost old `DB_PASSWORD`). Scope's fix is the smaller one: stop and ask if both the old `.env` and an existing `pg` are gone. Use it together with my C7 line.

5. medium - from gates #1, stale "checks no key" text (`llm.py:15`, `.env.example:25`, README 198). The new rule is that the key is required and `up` refuses without it. The old text says the opposite, and no gate catches it. I agree with gates #1: add `checks\s+no\s+key`, 0 matches, to G5. This is an invariant-text gap, not just wording.

6. medium - from scope #1, the README intro (line 230-231) says all setup runs after merge, while C7 needs `.env` with the key before merge. The admin gets two orders. I agree with scope #1: Design 4 must change the intro (steps 1-3 before merge, `deploy-app` after).

7. low - from scope #4, C7 has no yes/no that `deploy-app` accepts external `llm-phonetic-chess`. This adds to my #3 (template shape, A2). Agree. One yes/no line covers both.

SAME AS scope #5 for A4/C7 (`ls -ln` does not prove "works"). Agree: reword to "owner and mode printed, admin accepts".

SAME AS gates #3 for my #4 (C1 "deploy-app's port check passes" cannot be shown by dev). Agree with gates' fix: extract "published ports are exactly `127.0.0.1:8090`".

DISPUTE scope #3 (in part): keep the R6 test. It is the only check on the secrets invariant for the 401 path. Stating that `httpx` comes only through `openai` is the right fix. The plan already says to stop and ask if requirements change.

DISPUTE gates #2 (in part): agree with the extra asserts (1 request, 1 `add_attempt`, `finish()` in the fake). The "vacuous sentinel" point is fair, but it is the only gate on this invariant. Say so in the plan; do not drop it.

SAME AS gates #4: no extra work from my side. The G5/G6 coupling to `docs/project.md` should be written down, because it is what makes G7 enforce the rule change.

4. low - C1. "Piped into an extractor" names no tool, and the host has no Python or Node. An ad hoc `docker run ... python -c` over `config` output with scratch values is safe, but it is unstated. A wrong extractor could print the whole config. Fix: name the extractor (for example `grep -c` / `grep -o` on the JSON for the named facts) so the output is counts and facts only.


### gates

Round 1 fixes checked against the real files and all landed. Regexes G1, G2, G5, G6 and the G7 anchors were run by hand against compose.yaml, README (including the wraps at 195-196 and 270-271), docs/project.md lines 58, 99, 158, 168, 169, docs/architecture.md, docs/gotchas.md line 53, compose.dev.yaml and llm.py. Each fails today for missing behavior, and none matches the planned new text. R1-R5 pass today. R6: installed openai 1.109.1 found in a Docker snapshot under /home/dev/.local/share/docker (`auth_headers` returns `Authorization: Bearer <key>`). The httpx source was not read; it was not located.

1. medium - G5 (and G4), stale "checks no key" text. Three lines say the opposite of the new rule: `llm.py:15` ("The server checks no key"), `.env.example:25` ("The shared LLM checks no key") and README 198 ("the shared LLM checks no key, so leave it unset"). No gate matches them. G4 skips comment lines, and G5 and G6 only ban `apps` and `llm` network text. The build could leave README telling admins to leave the key unset while `:?` makes `up` refuse. Fix: add to G5 the case-insensitive pattern `checks\s+no\s+key`, 0 matches over the 9 files. It matches today in exactly those 3 files.

2. low - R6, no numbers. The plan asserts only "header carried" and "sentinel absent". `llm.py:346-354` raises on the first 401, so the test should assert: exactly 1 request seen by the transport; exactly 1 `add_attempt` call, with outcome `transport` and `status_code == 401`. The `log` fake also needs `finish()`, which `llm.py:353` calls inside the except block. Without it an `AttributeError` replaces the `TimeoutError`. The sentinel check is vacuous by design, since the test picks the body. The plan should say it guards only against the SDK echoing the key.

3. low - C1, "deploy-app's port check passes". `dev` cannot run or read `deploy-app`, so this cannot be shown. Fix: replace it with an extracted fact, "published ports of the merged `compose.yaml` config: exactly `127.0.0.1:8090`".

Cross-check with the other lenses (httpx 0.29.0 with `httpx.MockTransport(handler)` is confirmed installed by the coordinator, so R6's transport is valid):

5. SAME AS invariants #4 (C1 extractor unnamed; merges with my #3: name the extractor and print only counts and the published-ports list).
6. DISPUTE scope #3: `httpx` is a hard requirement of `openai` (installed together, 0.29.0), and the plan already says it comes through `openai` and says to stop and ask if a requirements change is needed. No change needed. Dropping `httpx` for a fake client would lose the only check of the real `Authorization` header, so R6 keeps it.
7. SAME AS scope #1 and invariants #2 (neither is a gate gap): README line 230-231 ordering and the missing `down`/`up` gotcha line are not covered by any gate. Both are doc edits; I agree they are real, but a gate on them is not warranted (docs are checked by review).
8. SAME AS invariants #1 and scope #2 (old `DB_PASSWORD`): not a gate issue. No gate can cover it; the C7 line they ask for is the right fix.
9. Not mine to judge: invariants #3, scope #4 and #5 concern C7 and A2 wording, not gates.

4. low - G7 and the Order of work. G7 passes if the strings are present on the anchor line. Stale old clauses are caught only by the G5 and G6 patterns, and I checked that all 3 old clauses are matched (rule 1 by G6 pattern 1, rule 2 by G5 `apps\s+stack`, rule 3 by G5 `` `apps` ``). That coupling is not written down. Fix: one sentence in G7 saying the old-text half is G5 and G6 on `docs/project.md`, so nobody trims `docs/project.md` out of G5 or G6.


### scope

1. medium - Design 4 README One-time setup versus C7. README line 230-231 today says to run all setup steps only after the PR is merged. C7 needs `/srv/stacks/phonetic-chess/.env` holding a non-empty `LLM_API_KEY` before merge. The plan rewrites the steps but never changes that intro, so the README and C7 give the admin opposite orders. Fix: add to Design 4 that the intro changes: steps 1-3 (clone, `.env`, data folder) run before merge; step 4 (`deploy-app`) and later run after merge.

2. low - Design 4 step 2. The old `DB_PASSWORD` lived in the `apps` user's `/home/apps/stacks/phonetic-chess/.env`. The plan says "keep the old `DB_PASSWORD`" but the `apps` user is gone, so that file may be gone too. Fix: add "if the old `.env` and an existing `pg` are both gone, stop and ask the owner" to step 2 (an existing `pg` with an unknown password cannot be used).

3. low - R6. It imports `httpx` directly, which is only a transitive dependency of `openai` and is not in `requirements.txt` ("Dependencies: Nothing else"). It also passes today, so it tests code this plan does not change. Fix: keep it, but state in the plan that `httpx` comes only through `openai`, or build the 401 with the fake client the other tests use and drop `httpx`.

4. low - C7. It does not ask the admin to confirm that `deploy-app` and the server template accept the new compose shape (external `llm-phonetic-chess`, A2 says the template is still the old `llm` shape). `deploy-app` refuses some compose shapes (port check). An early merge could still fail the deploy. Fix: add one yes/no to C7: "`deploy-app` accepts a compose file with external `llm-phonetic-chess`".

5. low - C7 third bullet. `sudo ls -ln` shows owners, not whether rootful postgres can use the folder, so it cannot prove "works" (A4). Fix: reword to "owner and mode printed and the admin accepts them", or drop the claim "works".

Cross-check with the other lenses:

6. medium - Stale "checks no key" text (from gates #1, which I missed). `llm.py:15`, `.env.example:25` and README 198 say the server checks no key, the opposite of the new rule. Design edits those places, but no gate matches them, so the build can leave the text in place. Fix: as gates #1, add `checks\s+no\s+key` (case-insensitive, 0 matches) to G5's existing file list. One pattern, no new file.

SAME AS invariants #1 for my #2 (old `DB_PASSWORD` source lost). Invariants adds a C7 line (admin carried the old password over, or `pg` is new and empty). Agree; it replaces my #5's wording too, since both concern the `pg` check.

SAME AS invariants #3 for A2 (template shape differs): agree, and it also covers my #4. One sentence in A2: a template shape that differs is a stop-and-ask.

SAME AS gates #3 in spirit for C1: `dev` cannot run `deploy-app`, so "deploy-app's port check passes" cannot be shown. Fix: print the published ports of the merged config, exactly `127.0.0.1:8090`.

DISPUTE gates #2 (in part): the extra R6 asserts (1 request, 1 `add_attempt`, `finish()` on the fake) are fine as build notes, but R6 passes today, so it should not grow into a gate. Keep it a regression check.

DISPUTE gates #4: not needed. G5 and G6 already list `docs/project.md`, and the plan's own text says so. A sentence adds nothing.

Not scope: invariants #2 (gotchas line for `down` needing the key) is small and I agree; invariants #4 (name the C1 extractor) is a gates matter, and I agree with its fix.

Checked, no finding: README commands use full paths (`install -m 600 <src> <dst>` needs no `cd` into the mode-700 folder); `sudoedit` after `install` works on a root-owned file; `sudo docker compose -f ... ps -a` prints no secrets and reads the `.env` as root; no change to the Models or Skills tables, `AGENTS.md` or anything outside this repo; the rest of C7 asks only for things dev cannot see (rootful network, key file, `.env` count).

## Decisions round 2

Facts used: the user said the `apps` user "runs nothing today", and the handoff shows the one-time setup was written for after PR #11 merged. So most likely there is no deployed stack and no `pg` yet. Coordinator-checked: `httpx` 0.29.0 with `openai` 1.109.1, `httpx.MockTransport(handler)` exists, and `openai/_client.py:315-320` `auth_headers` returns `{"Authorization": f"Bearer {api_key}"}`.

Disputes. Scope #3 against invariants and gates: keep R6 with `httpx`. It is the only check of the real header and of the 401 path. The plan now says `httpx` comes only through `openai`. Gates #2 against scope: the extra asserts go into R6, and R6 stays a regression check, not a gate, so both sides hold. Gates #4 against scope: gates wins. One sentence stops someone from trimming `docs/project.md` out of G5/G6, which would leave the old rule text ungated.

- invariants 1: **Applied another way.** README step 2 says a fresh install makes a new `DB_PASSWORD`. If a stack ever ran, the admin copies its old `.env` out of "the old stack folder" (no path, since G5 bans `/home/apps`). Data in `pg` with the password lost means stop and ask. C7 asks for the carried-over password or an empty `pg`.
- invariants 2: **Applied.** New `docs/gotchas.md` line for `set LLM_API_KEY in .env` on `up` or `down`.
- invariants 3: **Applied.** A2: a template shape that differs is a stop-and-ask, because rule change 2 would be false. C7 asks the admin.
- invariants 4: **Applied.** C1 names `grep -o` / `grep -c` on the JSON for named fields, so only counts and those fields print.
- invariants 5: **Applied.** Same as gates 1.
- invariants 6: **Applied.** Same as scope 1.
- invariants 7: **Applied.** Same as scope 4.
- gates 1: **Applied.** Checked `llm.py:15`, `.env.example:25` and README 198: each says "checks no key". G5 adds `checks\s+no\s+key`, case-insensitive, 0 matches.
- gates 2: **Applied.** R6 asserts 1 request, 1 `add_attempt` (`transport`, 401), and a raised `TimeoutError`. The fake has `finish()`, checked at `llm.py:353`. The plan says the sentinel check only guards against the SDK echoing the key.
- gates 3: **Applied.** C1 now claims "published ports exactly `127.0.0.1:8090`", not deploy-app's port check.
- gates 4: **Applied.** One sentence in G7 ties the old-text half to G5/G6 on `docs/project.md`.
- gates 5-9: **Applied.** All duplicates or cross-checks, handled in the lines above and below.
- scope 1: **Applied.** Checked README 230-231. Design 4 changes the intro: steps 1-3 can run before a merge, and step 4 deploys `origin/main` after it.
- scope 2: **Applied.** Same as invariants 1.
- scope 3: **Rejected** as a change to R6. See disputes. Its first option (say `httpx` comes only through `openai`) is in R6.
- scope 4: **Applied.** C7 asks whether `deploy-app` and the template accept external `llm-phonetic-chess`.
- scope 5: **Applied.** C7 says "owner and mode printed, admin accepts" instead of "works".
- scope 6: **Applied.** Same as gates 1.

## Review round 3

Three fresh graders on the round 2 changes. Findings copied as written.

### invariants

Round 2 fixes checked against the real files: all landed. Old-text anchors in `docs/project.md` (lines 58, 99, 168, 169) match what G5/G6/G7 expect. `checks\s+no\s+key` and the old `apps` text exist today in the files the plan edits. No invariant is broken by a round 2 change.

1. low - C1/C2 and Design 4 step 2, wording. C1/C2 say they run "while the root `.env` holds only scratch values". Dev's root `.env` may already hold the real `DB_PASSWORD` for the dev volume `phonetic-chess-dev_db_data`. Overwriting it with `x` locks dev out of that volume (Postgres ignores later password changes), and the plan never says to restore it. Fix: say C1/C2 run in a scratch copy of the two compose files (in the scratchpad dir) with a scratch `.env`, so the real root `.env` is not touched until C4.

2. low - Design 4 step 2. It says the admin copies the old `.env` "before removing that user", but "Server facts" says the `apps` user is already gone. The sentence tells the admin to do something that can no longer happen. Fix: replace with "if the old stack folder still exists, copy its `.env`; if it is gone and `pg` holds data, stop and ask".

SAME AS gates round 3: none. Gates found no problem; I agree.
SAME AS scope round 3 #1 for my #2 (apps user already gone, "before removing that user").

### gates

None.

Checked: `checks\s+no\s+key` (case-insensitive) hits today in `llm.py:15`, `.env.example:25`, README 198 and `docs/architecture.md:489` (wrapped "server checks no key"). The planned replacement text hits no G5 or G6 pattern. `test_compose_files.py` matches only on its docstring "apps stack" (line 3), which the plan edits. The `apps` fixture name and `test_g3_llm_network_*` test name match no pattern. R6 asserts are numeric and R6 stays a regression check.

Cross-check with the other lenses: invariants and scope files were still placeholders when read, so no SAME AS / DISPUTE marks.

### scope

1. low - Design 4, README step 2 (DB_PASSWORD note). It says the admin copies the old `.env` "before removing that user". The plan's server facts say the `apps` user is already gone, so the order cannot be followed and the note implies the old folder is still there. Smallest fix: "if the old `.env` still exists, the admin copies its `DB_PASSWORD`; if it is lost and `pg` holds data, stop and ask the owner." Drop "before removing that user".

Checked, no finding: README intro order (steps 1-3 before merge, step 4 `deploy-app` after) matches C7 and "Done when"; no extra step added. C7 holds only things dev cannot see. The new gotchas line, the `checks\s+no\s+key` pattern, the C1 `grep` extractor and the A2 stop-and-ask are each one line and needed. R6 stays a regression check, not a gate.

Cross-check: gates file says none (no conflict). Invariants file was still a placeholder when read, so no SAME AS / DISPUTE marks.

## Decisions round 3

No disputes. Invariants 2 and scope 1 are the same finding.

- invariants 1: **Applied another way.** No scratchpad copy needed: this worktree has no root `.env` today (gitignored, fresh worktree). C1 now says C1/C2 write a scratch `.env` here and never touch the main checkout's `.env`. For C4 the worktree `.env` gets dev's real key and a `DB_PASSWORD` that matches the dev volume in use.
- invariants 2: **Applied.** README step 2 drops "before removing that user", since the `apps` user is already gone. It now says: if the old stack folder's `.env` still exists, copy its `DB_PASSWORD`; if it is lost and `pg` holds data, stop and ask.
- gates: no findings. G5's note also lists `docs/architecture.md:489`, a fourth "checks no key" hit the grader found. Design 4 already edits lines 487-489.
- scope 1: **Applied.** Same as invariants 2.

The plan is frozen: status set to `frozen 2026-12-25`.
