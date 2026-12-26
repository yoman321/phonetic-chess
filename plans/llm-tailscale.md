# llm-tailscale: the AI's LLM calls go to homeserver's Qwen over Tailscale

_Status: frozen 2026-12-25. Risk: high._

Asked by the user: "now that homeserver can be accessed using a tailscale tunnel, change the groq llm to use the local homeserver llm". Production stays on AWS EC2 (CI `deploy` job, `scripts/deploy.sh`, `scripts/ci-deploy.sh`, `docker-compose.yml` + `docker-compose.prod.yml`). Only the LLM calls move.

User decisions, 2026-12-25: EC2 on the tailnet: "Not yet, I'll add it". Reach: "tailscale serve + ACL". Key: "Yes, ACL only". Fallback: "Drop Groq fully".

Facts from the coordinator, 2026-12-25:
- The user has already set the policy, using grants: `tag:phonetic-ec2` → a `hosts` alias `homeserver`, on `tcp:443` only, and `autogroup:member` → `*`.
- `tailscale serve --bg 8080` serves HTTPS on 443, with a certificate for the MagicDNS name only. So `LLM_BASE_URL` must be `https://<homeserver MagicDNS name>/v1`, never the 100.x IP. Neither value goes in git.
- The backend runs in a container. If the container cannot resolve the name, the fix is on the admin side (container DNS), never a hardcoded IP.

## Goal

1. **Every AI move would fall back on homeserver.** `llm.py` calls Groq with a Groq key. llama.cpp answers HTTP 500 to `reasoning_format` (measured for PR #11), and with no effort sent it thinks at `high`, which is slow.
2. **The box has no way to name the LLM.** The URL holds a private tailnet name, so it cannot be in git. If it is missing, every AI move silently becomes an engine move.
3. **Docker on EC2 may not resolve MagicDNS names.** The backend container would get "name not found" while the host works.
4. **A dead Groq key path.** The Parameter Store read, the tmpfs key file, the key-change recreate, `GROQ_API_KEY_FILE` and their docs and tests guard a key that no longer exists.
5. **Admin steps are missing.** Agents cannot run `sudo` on homeserver or touch AWS. The user needs the exact steps.
6. **Public repo.** No tailnet name, tailnet IP or admin name may enter git.

**Done when**
- G1-G8 seen failing first, then pass. R1-R4 pass. Verify passes in Docker on homeserver and in CI.
- C1-C5 done, output in the PR body, with the pre-build probe (one real AI move from a dev container, `off`: 1.6 s, legal, chat line).
- The user has OK'd the invariant changes below.

## Design

### 1. `backend/controller_operations/llm.py`
- Delete `_read_groq_key`, `GROQ_API_KEY`, `GROQ_BASE_URL`.
- `LLM_BASE_URL = os.environ.get("LLM_BASE_URL") or "http://127.0.0.1:8080/v1"`. The default is the shared LLM from a dev shell. It must work there: `application.py` imports `llm` (via `controller.sessions` → `sessions_ops`) before `load_dotenv()` runs, so the dev shell never sees `backend/.env` at import time. Production cannot fall back to it (Design 2).
- `OpenAI(api_key="not-needed", ...)` as a literal. No `LLM_API_KEY` knob: the user said no key, and the smallest change is no setting. An explicit `api_key` also means the SDK never reads `OPENAI_API_KEY` (C2).
- `LLM_MODEL` defaults to `qwen4-35b-a3b`. `LLM_REASONING_EFFORT` defaults to `off`. Both calls send `extra_body={"reasoning_effort": LLM_REASONING_EFFORT}` only. Old `llm_calls` rows keep `none`, no backfill. llama.cpp sends no `completion_tokens_details`, so `reasoning_tokens` stays NULL (R1).
- `SDK_MAX_RETRIES`, `LLM_TIMEOUT` (30) and `LLM_MAX_TOKENS` (400) stay. The probe's 1.6 s gives no reason to tune them. Rewrite the Groq comments (rate-limit bucket, withdrawn model, pre-emptive refusal) to say why for llama.cpp: 400 caps how long one reply holds a slot shared with other apps. Docstrings say "the LLM", not "Groq".
- No transport or unexpected error text reaches the API (invariant change 1). The two catch-alls (`except Exception`, `llm.py:392-393` and `:530-531`) build `ValueError(f"unexpected {type(e).__name__}")`, not `ValueError(str(e))`. The two transport raises (`llm.py:372` and `:523`) become `TimeoutError(type(e).__name__)`, not `TimeoutError(str(e))`. These texts become the `detail` of `llm_bad_response` and `llm_unavailable` (`sessions_ops.py:357,360,649,651`), which the API returns. An unexpected error's text, or an `APIStatusError` carrying a proxy's 502 body, may hold the URL; the type name cannot. The full text still goes to the log line and, on the move path, to `error_detail`; both stay on the box. The frontend never reads `detail` (grep of `frontend/src`: 0 hits). Gate G8. The content branches (`except (json.JSONDecodeError, KeyError, _BadShapeError, ValueError)`, `llm.py:373`, and `except (ValueError, KeyError)`, `:524`) keep their own text: today it is the plan's own messages or the model's output, never the URL. They stay as is: they re-raise the original exception, and `test_notation_tolerant_moves.py:244` matches its text.
- `backend/tests/conftest.py` (N4), built with the implementation, not in the gate commit: today a missing key makes Groq answer 401; with no key, the default would really answer. Add an autouse fixture `real_llm_guard`, off when `LLM_LIVE` is set. It monkeypatches `llm._client` with a stub that has `max_retries = llm.SDK_MAX_RETRIES` and a `calls` count. Every `chat.completions.create` and `chat.completions.with_raw_response.create` adds 1 to `calls`, then raises `APIConnectionError(request=httpx.Request("POST", "http://guard.invalid/v1"))` (C2 checks that signature; `httpx` comes with `openai`, no requirement change). The raise stops the retry loop at once, with no backoff sleeps. The stub's `check()` calls `pytest.fail` when `calls` is above 0, and the fixture calls it at teardown. A raise alone would not do: `ai_turn` catches every `Exception` (`sessions_ops.py:532`) and falls back. Fakes that set `_client` or `_client_override` still win. No closed-port env var: the stub already stops every call, and one mechanism is enough. No existing test turns red: on 2026-12-25 the main session ran the whole suite (482 tests, with the database, on origin/main) under a temporary autouse stub on `llm._client` that counted `create()` calls, and 0 tests reached it. None found.

### 2. Where `LLM_BASE_URL` lives on the box
We use the box's **root `.env`** (`<DEPLOY_DIR>/.env`, gitignored by `.gitignore:2`). The value is `https://<homeserver>.<tailnet>.ts.net/v1`. `docker-compose.prod.yml` reads it as `LLM_BASE_URL: ${LLM_BASE_URL:?set LLM_BASE_URL in the .env next to docker-compose.yml}` under `backend.environment`. Compose reads that file for `${}` (A1).

We weighed three places. **`backend/.env`** needs no new machinery, but unset only shows when the backend runs, so AI moves fall back silently. To make it loud, `llm.py` would need a production-only switch. **A Parameter Store String** keeps the AWS read and region plumbing this feature removes. **The root `.env`** is loud and early: unset or empty, every compose call fails at `docker compose build`, before any container changes, and the old version keeps running. It is also not `backend/.env`, so the deploy invariant ("never reads, prints or changes `backend/.env`") holds. A changed value changes the backend's config, so `up -d` recreates it (A2). README also gives a forced recreate of `backend frontend` for a URL change, and says in bold: set it on EC2 before merging.

`docker-compose.prod.yml` keeps its role as the production-only override. Its Groq secret goes. `deploy.sh` keeps `export COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml`.

### 3. Docker DNS on EC2
The repo adds no DNS setting. Container DNS is the admin's side, per the coordinator, and this keeps every 100.x address out of git. The likely failure: the host uses systemd-resolved. Docker then forwards container lookups to the upstream resolvers, which skips resolved's per-link tailnet route, so `*.ts.net` returns NXDOMAIN while the host itself resolves fine. README has two checks, and both print only an HTTP status:
- **Before the merge:** `docker run --rm --network <project>_default -e U=https://<homeserver MagicDNS name>/v1 python:3.12-slim python -c "<urllib GET U+'/models', print .status>"`. Expect `200`. Using the compose network matters: it uses the same embedded DNS as `backend`.
- **After the deploy:** `docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T backend python -c "<same, reading os.environ['LLM_BASE_URL']>"`. Expect `200`.

If the name does not resolve, the documented fix is admin-side: Docker's daemon DNS setting on the box. Point it at Tailscale's resolver first, then the VPC resolver, so builds still resolve public names. Then restart Docker and re-run the check. Never put the IP in `LLM_BASE_URL`: TLS would fail. C5 checks the daemon setting's name against Docker's docs.

### 4. Remove the Groq key path
- `scripts/deploy.sh`: delete the region check, `secret_dir`, step 2 (the Parameter Store read, the tmpfs check, the key file, `recreate-pending`) and the `--force-recreate` block. Steps left: sha check, HEAD check, build, db, schema, `up -d`, health. Without a key there is nothing to compare, and a URL change recreates the backend through its config (Design 2).
- `scripts/ci-deploy.sh`: the box command becomes `sh scripts/deploy.sh {sha}`. Drop the region argument from the heredoc and its comment. `AWS_REGION` is still validated and exported, because the runner's own `aws` calls need it. `.github/workflows/ci.yml` is unchanged: no step reads the key.
- Delete `backend/tests/test_groq_key_file.py`. Move these tests to the new spec: `test_deploy_script.py` (G3; its `docker` stub records only `COMPOSE_FILE`, and `GROQ_SECRET_FILE`, `STEP_AWS`, `PSTORE_SECRET` and the secret-dir fixture go), `test_ci_deploy_script.py` (G4), `test_llm_call_log.py:101,106` (`GROQ_BASE_URL` → `LLM_BASE_URL`), and the `reasoning_format == "hidden"` asserts in `test_move_prompt_shape.py:288` and `test_machine_readable_move_prompt.py:254`, which become "key absent". No other test uses a removed name: the rest name Groq only in comments or fake error strings, and stay.
- `frontend/src/modules/GameView/GameView.jsx:274` shows players "Groq is unavailable right now, please try again in a moment". It becomes "The AI is unavailable right now, please try again in a moment". Added by the main session: outside the brief's file list, but no other task runs next to this one, and the old text would be false (A8).
- Docs. `.env.example`: drop Groq; add the `off` and `qwen4-35b-a3b` defaults and a commented `LLM_BASE_URL` with both dev values: unset for the backend run from a shell (the default), `http://10.0.2.2:8080/v1` for Compose dev on homeserver (inside a container, `127.0.0.1` is the container). The `docker-compose.yml` header says the same, in comments only. `README.md`: rewrite the setup text (benchmarks, How It Works, Stack, Running Locally), the env list (drop both Groq vars, add `LLM_BASE_URL`, `LLM_MODEL`, `LLM_REASONING_EFFORT`), the deploy steps (drop the key read) and the cost notes (no per-token bill; the LLM is shared). Delete the "Groq key in Parameter Store" section. Add the Design 5 steps. `docs/project.md`: CI note, the Commands note on paid calls, Stack, Infra, Paid calls (the LLM is free but shared: no load tests; `LLM_LIVE` plus the judge are still asked first), the invariants below, and the Verify-in-Docker commands restored from `git show cb1f634:docs/project.md` (homeserver has no venv or node). Before pasting, the block is checked against G6 (0 `groq`) and R2 (no IP or `.ts.net` name outside the allowed set), and for any key or `.env` step; a hit is reworded and logged in `handoff.md`. `docs/architecture.md:28,73,482-496,540`. `docs/gotchas.md`: delete the `api.groq.com` and Parameter Store entries. Make the `backend/.env` restart entry provider-neutral. Add two: the 8080 clash on homeserver, and the in-container DNS check. `handoff.md`.

### 5. README admin steps (no real names, placeholders only)
In order, all before the merge except the last two:
1. On homeserver, as the admin account: `sudo tailscale serve --bg 8080` (the help's own example form), then `tailscale serve status`. This serves HTTPS on 443 with a certificate for the MagicDNS name only.
2. The policy, which the user has already set, written out in grants form. `tagOwners` for `tag:phonetic-ec2`. A `hosts` alias `homeserver: <homeserver tailnet IP>`, typed in the admin console only. Two grants: `{"src":["tag:phonetic-ec2"],"dst":["homeserver"],"ip":["tcp:443"]}` and `{"src":["autogroup:member"],"dst":["*"],"ip":["*"]}`. Two warnings. First, the default allow-all policy lets every tailnet device use the LLM, and reach the EC2 box. Second, replacing the default must keep your own access (the `autogroup:member` grant), or you lock yourself out. An optional policy `tests` block is included only if C5 confirms it works with grants.
3. On EC2: install Tailscale, then `sudo tailscale up --advertise-tags=tag:phonetic-ec2` (C5 checks the flag).
4. **Set it on EC2 before merging.** Add one line, `LLM_BASE_URL=https://<homeserver MagicDNS name>/v1`, to `<DEPLOY_DIR>/.env`. Create the file only if it is absent; never overwrite it, since Compose may already read other values from it. The MagicDNS name, never the IP. Run the pre-merge container check (Design 3) and get `200`.
5. **Clear old LLM settings on EC2 before merging.** `env_file` loads the box's `backend/.env`, and its values beat the new defaults (a Groq model name would reach llama.cpp). Run `grep -oE '^(LLM_MODEL|LLM_REASONING_EFFORT|LLM_MAX_TOKENS|LLM_TIMEOUT|LLM_MAX_RETRIES)=' backend/.env`: it prints names only, never values. Delete each line it names.
6. Merge. If the deploy fails on a missing `LLM_BASE_URL`, nothing changed: fix the file and re-run the job.
7. Run the post-deploy check, then play one single-player AI move and see a chat line (a fallback move has none).

Then a separate section, `#### Retiring the Groq key` (optional, as admin): delete the `/phonetic-chess/GROQ_API_KEY` parameter, the instance role's `ssm:GetParameter` statement (keep its SSM-managed policy: Run Command needs it), any `GROQ_API_KEY` line in the box's `backend/.env`, `/run/phonetic-chess`, and the key in the Groq console.

## Invariants this keeps
- Every move is legal. When the LLM is down or the tunnel fails, AI turns play `rank_moves`' first move, checked against the full legal set, with NULL context. `say` and `explain` fail with their existing errors.
- `LLM_MAX_RETRIES` stays capped at 3. A missing value stays null. The game never reads analysis tables.
- The AI chat line, `HEARD`/`CHAT`/`CHAT_SUMMARY` and `ai_mood` are untouched.
- One gunicorn worker. `schema.sql` is untouched. The test suite only touches the throwaway database.
- Compose publishes only `127.0.0.1:8080`. The project adds no listener: the EC2 box only dials out. homeserver's LLM is exposed on the tailnet by `tailscale serve`, to `tag:phonetic-ec2` and to every member (`autogroup:member`), as the user decided and set on 2026-12-25 ("tailscale serve + ACL").
- The deploy never reads, prints or changes `backend/.env`, and never writes or prints the root `.env`. It never prints environment, compose config or container logs. It is off until `DEPLOY_ENABLED`. One deploy at a time. Actions pinned to SHAs.

## Gates
All fast tier, in `backend/tests/`. Comment lines (first non-blank `#`) are dropped first, except in G6.

- **G1** `test_llm_provider.py`. Imports `llm` in a fresh process with env `PATH`, `HOME` only and prints values.
  - Empty env: exit 0. `LLM_BASE_URL == "http://127.0.0.1:8080/v1"`, and `str(_client.base_url).rstrip("/")` equals it. `LLM_MODEL == "qwen4-35b-a3b"`. `LLM_REASONING_EFFORT == "off"`. `_client.api_key == "not-needed"`. `LLM_MAX_TOKENS == 400`. `_client.timeout == 30`. `_client.max_retries == 3`.
  - Env `LLM_BASE_URL=http://10.0.2.2:8080/v1`, `OPENAI_API_KEY=K_SENTINEL`, `GROQ_API_KEY_FILE=/nonexistent`: exit 0 (today: non-zero). Base URL is that value. `api_key == "not-needed"`. 0 `K_SENTINEL` in the output.
  - `LLM_BASE_URL=""` gives the default.
  - `LLM_REASONING_EFFORT=high` gives `CallLog(...).call_record()["reasoning_effort"] == "high"` and `["sdk_max_retries"] == 3`.
  - `hasattr` is False for all 4 of `GROQ_API_KEY`, `GROQ_BASE_URL`, `_read_groq_key`, `LLM_API_KEY`.
- **G2** `test_llm_provider.py`, with a fake client that records kwargs. One call each to `pick_move_with_llm` and `pick_ai_move_with_llm` (via `_client_override`) and to `explain_move_with_llm` (via `monkeypatch.setattr(llm, "_client", fake)`), after `monkeypatch.setattr` of the three `LLM_*` constants to the literals. Each of the 3 calls: `extra_body == {"reasoning_effort": "off"}` (1 key), `max_tokens == 400`, `model == "qwen4-35b-a3b"`.
- **G3** `test_deploy_script.py`, moved to the new spec. With `AWS_REGION` and `DEPLOY_SECRET_DIR` unset: rc 0. Steps are exactly `[rev-parse, build, up --no-recreate db, pg_isready, psql, up -d, curl]`, 7 steps. 0 `aws` calls (the stub records them). 0 `--force-recreate`. Every docker call sees `COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml`. The script's non-comment text has 0 each of `aws `, `GROQ`, `get-parameter`, `--force-recreate`, `recreate-pending`, `tmpfs`, `.env`, `LLM_BASE_URL` (`up -d --no-recreate db` stays). The first-failing-step, 30-tries, bad-argument, HEAD and root tests stay, on the new step list. Removed with the key: the 0600/tmpfs/region/failed-read/empty-value tests and key-change G1-G5, R1, R2.
- **G4** `test_ci_deploy_script.py`. The 8th SSM command is exactly `sh scripts/deploy.sh {sha}`. 0 of the 8 commands hold `AWS_REGION`. The box run's stub logs `deploy.sh {SHA}`. `BAD_INPUTS` keeps both `AWS_REGION` cases.
- **G5** `test_compose_prod.py`, on `docker-compose.prod.yml`. Raw text, comment lines dropped, no YAML parser (PyYAML is not a dependency).
  - The lines between `^services:` and the next unindented line, or end of file when there is none (as after the build), that match `^  ([A-Za-z0-9_-]+):\s*$` give exactly `["backend"]`. `LLM_BASE_URL: ${LLM_BASE_URL:?` appears 1 time, after the `  backend:` line. 0 each of `GROQ`, `secrets:`, `env_file`, `dns:`, `extra_hosts`.
  - On `docker-compose.yml`: 0 `LLM_BASE_URL`, 0 `dns:`, 0 `secrets:`.
- **G6** `test_no_groq.py`, raw text.
  - `backend/tests/test_groq_key_file.py` does not exist.
  - Case-insensitive `groq` count is 0 in: `backend/controller/`, `backend/controller_operations/`, `backend/*.py`, `scripts/`, both compose files, `.env.example`, `.github/workflows/ci.yml`, `docs/project.md`, `docs/architecture.md`, `docs/gotchas.md`, `frontend/src/`, `frontend/index.html`. In `README.md`, every line with `groq` lies in the `#### Retiring the Groq key` section: its heading line through the line before the next heading of level 1-4.
- **G7** `test_llm_provider.py`, N4. A test with no LLM fake that does not name `real_llm_guard` (the autouse fixture applies by itself, so the gate commit has no "fixture not found" error). First: `isinstance(llm._client, openai.OpenAI)` is False. Today it is True, because conftest's guard is built with the implementation, so G7 fails for the missing guard. Then, with the fast-tier fakes `_ai_game`, `E4_ROW` and `_db`, imported from `tests.test_single_player_ai` (as `test_ai_chat_voice.py` already does), run `ai_turn`: the rank-1 engine move is played and `llm._client.calls == 1`. `llm._client.check()` raises `pytest.fail.Exception`. Set `calls = 0`: `check()` returns, so this test's own teardown passes.
- **G8** `test_llm_provider.py`, invariant change 1. Backoff made 0 (`_sleeper` for the move path, `llm.time.sleep` patched for explain). Two cases, each run through `pick_move_with_llm` and `explain_move_with_llm`:
  - A fake client raises `RuntimeError("boom https://llm-sentinel.invalid/v1")` on every call. Each raises `ValueError` whose text is exactly `unexpected RuntimeError` (the `llm_bad_response` `detail`).
  - A fake client raises `APIStatusError("boom https://llm-sentinel.invalid/v1", response=httpx.Response(502, request=req), body=None)`, `req` as in R4. Each raises `TimeoutError` whose text is exactly `APIStatusError` (the `llm_unavailable` `detail`).
  - 0 `sentinel` in all 4 texts. Fails today: `str(e)` keeps the URL in both paths.

Regression (pass before and after):
- **R1** `CallLog.add_attempt(..., usage=U)` with `completion_tokens_details=None`: `reasoning_tokens is None`, and `prompt_tokens` and `completion_tokens` are kept.
- **R2** `test_public_repo.py`, revived from `cb1f634`. A guard for later commits, not a failing-first gate.
  - Same walk and skips.
  - Allowed IPv4 is {`127.0.0.1`, `0.0.0.0`, `10.0.2.2`, `172.17.0.2`}, plus the network address of Tailscale's range, which no device holds and which the frozen Review round 1 text below quotes. Any other address fails, so every tailnet IP does. No other file writes the range in dotted form; the README's resolver advice names Tailscale's resolver in words.
  - Two edits to the old name test: the `tailscale` word ban is dropped, and the `.ts.net` regex becomes `(?i)[a-z0-9-]+\.ts\.net\b`, run on every file but itself, `plans/` included. The one allowed match is `example.ts.net` (a test sentinel quoted in Review round 1). The placeholder `<homeserver>.<tailnet>.ts.net` and `*.ts.net` do not match.
  - The `PRIVACY_EXTRA_NEEDLES` part is kept (homeserver only; unset in CI).
- **R3** The existing AI-fallback tests in `test_single_player_ai.py` (a raised LLM call → `rank_moves`) pass unchanged.
- **R4** `test_llm_provider.py`. A guard, not failing-first: it passes before and after, because the SDK's own texts for these errors hold no URL today (C2 reads them), and after the build only the type name is passed on. A transport error's text becomes the `detail` of `llm_unavailable` (`sessions_ops.py:357,649`), which the API returns. A fake client raises, one case each, a real `APIConnectionError` and a real `APITimeoutError` on `req = httpx.Request("POST", "https://llm-sentinel.invalid/v1")`. For both cases, `pick_move_with_llm` and `explain_move_with_llm` each raise `TimeoutError` whose text has 0 `sentinel`. The plain-exception path and an error text that holds the URL are G8.

Checks (output in the PR body):
- **C1** Dev live check, 3 calls total, not a load test (the probe already covered `pick_ai_move_with_llm`). In `python:3.12-slim` with the Verify venv, `LLM_BASE_URL=http://10.0.2.2:8080/v1`, on the start position: `pick_move_with_llm` once (uci in python-chess's legal set: True), `explain_move_with_llm` once (intent and rationale non-empty), and one raw `llm._client.chat.completions.create` with the plan's `extra_body`, printing `usage.completion_tokens` and whether the message has a non-empty `reasoning_content`. `off` works when that is False and `completion_tokens` is under 400. Print seconds per call. Over 10 s for any call fails C1: stop and report. The tailnet path is first used by README step 7.
- **C2** SDK source in that venv, file:line in the PR: an explicit `api_key` skips `OPENAI_API_KEY`; `extra_body` is merged into the body; `base_url` gets a trailing slash; which errors `max_retries` retries; how `APIConnectionError`, `APITimeoutError` and `APIStatusError` build their text (whether the request URL can appear); the constructor signatures used by the guard, R4 and G8 (`APIConnectionError(request=)`, `APITimeoutError(request=)`, `APIStatusError(message, response=, body=)`).
- **C3** The only check of N2: manual, run on the final `docker-compose.prod.yml`. Real Compose on homeserver, with a scratch root `.env` (`LLM_BASE_URL=https://example.invalid/v1`) and a scratch `backend/.env`. `docker compose -f docker-compose.yml -f docker-compose.prod.yml config --format json`, piped to python, prints only whether `backend.environment.LLM_BASE_URL` equals the scratch value (True). Without the root `.env`: non-zero exit, and stderr names `LLM_BASE_URL`.
- **C4** Privacy grep of added lines, excluding `plans/` and `test_public_repo.py`, run once per pattern with the hit count pasted: `[a-z0-9-]+\.ts\.net`, IPv4 outside the allowed set, `gsk_`, and the extra needles. Expected 0 each.
- **C5** Check every README command against `--help`: the saved serve help, plus `tailscale up --help`, `docker run --help`, `docker compose exec --help` and `dockerd --help` (the daemon DNS option) on homeserver. Check the policy grant keys (`tagOwners`, `hosts`, `grants` with `src`/`dst`/`ip`, `autogroup:member`, and `tests` with grants) against Tailscale's docs. A key that cannot be checked is marked unverified in the README.

## Assumptions
- A1 Compose reads `<project dir>/.env` for `${}`, and `:?` fails on unset or empty. C3 proves this on Compose 2.40.3. README has the box check `docker compose version`.
- A2 A changed interpolated `environment:` value recreates `backend` on `up -d`. README forces a recreate after a URL change anyway.
- A3 The EC2 bridge network reaches homeserver's tailnet IP through the host's `tailscale0` (Docker masquerade). The Design 3 checks prove it.
- A4 `tailscale serve --bg` persists across reboots. Its Let's Encrypt certificate passes `certifi`. It does not time out a 30 s reply.
- A5 llama.cpp, started with no key, ignores `Bearer not-needed`. C1 shows it.
- A6 The EC2 host likely uses systemd-resolved (Amazon Linux 2023), so the container DNS check may fail at first. The fix is admin-side (Design 3).
- A8 The GameView message change is a wording fix, not a product change: the old text names a provider that is gone.
- A7 C1's time on direct `10.0.2.2` is close to production. Tailscale adds the network trip.

## Out of scope (to `BACKLOG.md` and `handoff.md`)
- On homeserver, `docker compose up` cannot bind `127.0.0.1:8080`, because the LLM owns it. The port is fixed by an invariant.
- Worst-case wait. With `SDK_MAX_RETRIES` 3 and `LLM_MAX_RETRIES` 3, a sick LLM can hold one `say` for about 3 minutes. Proxy read timeouts were not checked. Measure before tuning.
- nginx resolves `backend` once at start. A plain backend recreate depends on the deploy health check to catch a stale address. This is not new.
- Old `plans/` and `.claude/` still name Groq. Rate limiting and open CORS.

## Invariant changes (OK'd by the user, 2026-12-25)
1. Old: "Secrets are never logged and never returned by the API. `GROQ_API_KEY` never reaches a log line, an error body or the frontend bundle. A player token goes only to its own player: never into a log line or a socket broadcast."
   New: "Secrets are never logged and never returned by the API. A player token goes only to its own player: never into a log line or a socket broadcast. The production `LLM_BASE_URL` names a private host: it lives only in the box's root `.env`, never in git, an API response, the frontend bundle or CI output. It is not a secret: server logs, which stay on the box, may hold it."
2. Old: "`deploy.sh` reads `GROQ_API_KEY` from Parameter Store into a 0600 root-only file on tmpfs and never prints it. (Rewritten with the user's approval, 2026-12-16, `plans/param-store-secrets.md`.)"
   New: "`deploy.sh` makes no AWS call, never prints `LLM_BASE_URL`, never writes the root `.env` and never prints its contents. (Rewritten with the user's approval, 2026-12-16, `plans/param-store-secrets.md`, and 2026-12-25, `plans/llm-tailscale.md`.)" The rest of that invariant stays word for word.

New invariants (additions):
- N1 No LLM key exists. `llm.py` sends the placeholder `not-needed` and never reads `OPENAI_API_KEY`. The Tailscale policy (`tag:phonetic-ec2` → homeserver:443, plus the user's own `autogroup:member` grant) is the only access control on the production LLM.
- N2 In production, `LLM_BASE_URL` comes only from `docker-compose.prod.yml`'s `${LLM_BASE_URL:?…}`. Unset or empty, the deploy fails before any container changes.
- N3 The repo is public. Git never holds a tailnet machine name, any tailnet IP (Tailscale's CGNAT range), or the admin account's name. Placeholders like `<homeserver>.<tailnet>.ts.net` are allowed. `LLM_BASE_URL` always uses the MagicDNS name, never an IP.
- N4 The test suite never reaches a real LLM unless `LLM_LIVE` is set. A test that reaches `llm._client` without a fake fails, even when the AI fallback hides the error.

## Open questions
- Q1 **Answered 2026-12-25.** The user's words: "Yes, OK both". Q1 was: the two rewrites above, as worded after round 1 (change 1 now says logs may hold the URL; change 2 adds the root `.env` rule). Nothing else goes to the user. I found no reason to keep any Groq piece. `docker-compose.prod.yml` stays, but holds only the URL. `AWS_REGION` stays in `ci-deploy.sh` for the runner's own AWS calls.

## Review round 1

Three lenses, cross-checked. Findings copied as written; `SAME AS` marks show duplicates, which are decided once. Disputes stay next to the finding they dispute (each lens lists its own at the end).

### invariants


1. **Medium.** Gates G6, Invariant change 1 ("the backend never logs it"). The new invariant has no real gate.
   - G6 only counts non-comment lines with `LLM_BASE_URL` in `llm.py`. The existing code logs `type(e).__name__, e` (llm.py:383, 402, 528, 534) and re-raises `TimeoutError(str(e))` (372, 523).
   - Whether an openai or httpx error string can hold the host name cannot be checked: there is no `backend/.venv`, and the SDK is pinned in `backend/requirements.txt`. C2 does not cover error text.
   - Fix: add a gate. A fake client raises `APIConnectionError` and `APITimeoutError` built on a request to `https://sentinel.example.ts.net/v1`. Run `pick_ai_move_with_llm`, `pick_move_with_llm` and `explain_move_with_llm` under `caplog`. Assert 0 hits of `sentinel` in log text and in the `ApiError` code or body. Add C2: read the SDK error messages in the venv.

2. **Medium.** Design 1 (conftest) and G7, invariant N4. "A test that forgets its fake must fail" is false.
   - A closed port makes the call raise. In an AI turn, a raise is caught and `rank_moves` plays instead (the approved fallback). R3 says so. A test that forgot its fake passes without a sound.
   - G7 checks only the constant, so N4 has no behavioral gate.
   - Fix: make conftest add an autouse fixture. Without `LLM_LIVE`, it replaces `llm._client` with a stub that counts `.chat.completions.create` calls and raises. Fakes still override it. A test then fails if the count is above 0 at teardown. An `AssertionError` would not do: it is an `Exception`, so the fallback would hide it.

3. **Medium.** "Invariants this keeps" says "Nothing new listens on the tailnet". README step 1 runs `tailscale serve --bg 8080`, and Design 5 grants `autogroup:member` to `*`.
   - That makes the shared LLM, which client apps use, reachable on HTTPS 443 to every tailnet member.
   - This is the "reachable beyond localhost" item under Stop and ask (Security). The user chose "tailscale serve + ACL", so the choice is covered. The text is false and the log does not say it.
   - Fix: reword to "the project adds no listener; homeserver's LLM is exposed on the tailnet by `tailscale serve`, decided by the user 2026-12-25". Log that decision in `## Decisions`.

4. **Medium.** Invariant change 2, and the unchanged invariant "The deploy never reads, prints or changes `backend/.env`".
   - The deploy now depends on the root `.env`, which every compose call reads. N2 says that. Neither rewrite says whether the deploy may read or print it.
   - Fix: add to the rewritten invariant: "`deploy.sh` never writes the root `.env` and never prints its contents". Add a G3 assertion that the script's non-comment text has 0 `.env`.
   - The `<date>` placeholder in the rewrite must be filled in with the OK's date.

5. **Low.** N2, "Unset or empty, the deploy fails before any container changes". It is proved only by C3, a manual check, not a gate.
   - G3's step list shows the order of the stub calls. It does not show that the missing variable fails.
   - Fix: say that C3 is the gate for N2 and must be run against the final `docker-compose.prod.yml`. Or add a fast test that runs `docker compose config` through the stub only when `docker` exists.

6. **Low.** Design 1, `SDK_MAX_RETRIES` rationale. It claims the worst wait goes from 4 x 30 s to a figure under nginx's 60 s. `say` and the move paths loop up to `LLM_MAX_RETRIES` = 3 times, each with up to 2 x 30 s. The worst case is still about 180 s.
   - The invariant (cap at 3) is kept. The stated reason is wrong, and it will mislead the later `LLM_TIMEOUT` decision from C1.
   - Fix: state the real worst case, or drop the nginx claim.

5a. SAME AS gates #2 (finding 5 above).
1a. SAME AS gates #5 (partly: both want the "never logs it" scan to cover logger and ApiError calls).
6a. SAME AS scope #4 (finding 6 above).

7. **Low.** Facts the plan relies on that cannot be checked here: `reasoning_effort: "off"` accepted by llama.cpp, `Bearer not-needed` ignored (A5), SDK `base_url` trailing slash and retry behavior (C2). All are left to C1 and C2 on homeserver. They are flagged here only so that "unverified" is explicit. The coordinator's probe (one real AI move, 1.6 s, legal, chat line) shows that the `10.0.2.2` path works. It does not cover `off` as an effort value or the tailnet path.

#### Cross-check additions

8. **High.** G3 and the invariant "deploy makes no AWS call". G3 bans `recreate` in the script's non-comment text, yet requires the step `up --no-recreate db` (deploy.sh:109), which Design 4 keeps. G3 can never pass. This is the gate for rewritten invariant 2. (From gates #1; confirmed at deploy.sh:109.) Fix: ban `--force-recreate` and `recreate-pending`.

9. **Medium.** Invariant N1 and N2, with `docker-compose.yml:33` (`env_file: ./backend/.env`). Only `environment:` entries beat `env_file`. A stale `LLM_MODEL`, `LLM_REASONING_EFFORT` or `LLM_MAX_TOKENS` in the box's `backend/.env` overrides the new defaults, and a Groq model name would go to llama.cpp. The deploy invariant bars the deploy from reading that file, so a check cannot live in `deploy.sh`. (From scope #1.) Fix: a README step that names the keys to remove, with `grep -c`, never printing values.

DISPUTE gates #2: the fix says CI "must have docker" and a gate may call real `docker compose config`. That makes the fast tier need Docker. The skip check bars skips, so the tier would fail wherever docker is absent. Keep C3 as the check for N2 and say so, as my #5 does.

### gates


1. HIGH. G3, deploy.sh text ban. G3 bans `recreate` in the script's non-comment text. It also requires the step `docker compose up -d --no-recreate db`, and Design 4 keeps that line (`deploy.sh:109`). `--no-recreate` contains `recreate`, so G3 can never pass. Fix: ban `--force-recreate` and `recreate-pending` instead. Or ban `recreate` only after removing the `--no-recreate` match from the scan.

2. MEDIUM. SAME AS invariants #5. N2 has no gate. N2 says an unset or empty `LLM_BASE_URL` fails the deploy before any container changes. G5 only counts the string `${LLM_BASE_URL:?` in the file. A misspelled variable would pass G5. `deploy.sh` is tested against a docker stub, so the stub cannot show the failure either. C3 is a manual check with no gate. Fix: add a gate in `test_compose_prod.py` that runs the real `docker compose -f ... config`. It must run the same way in the CI `test` job. Check for the docker binary and `skip` only if it is absent. The skip check in `docs/project.md` fails on any skip, so CI must have docker. With the root `.env` absent, assert a non-zero exit and `LLM_BASE_URL` in stderr. With it set, assert the value reaches `backend.environment`. Otherwise, say in the plan that N2 is checked by hand only.

3. MEDIUM. N3 and R2 are never seen failing, and R2 as written would fail on the plan's own text. Re-checked against the saved `cb1f634` test. R2 passes before the work (the old file says "the tree already passes it"), so N3 has no failing-first gate. Worse: `test_r3_only_allowed_ip_addresses` walks every file, `plans/` included (only the `tailscale` and `ts.net` test skips `plans/` and itself). Its IPv4 regex matches `100.64.0.0` in the text `100.64.0.0/10`. That text is in this plan (R2 bullet, N3) and will be in `plans/llm-tailscale.md` after the freeze, so R2 fails once revived. The plan's "Same walk and skips" does not cover this. Fix: write "the CGNAT range" in the plan, README and docs instead of the literal. Or make R2 skip `plans/` for the IPv4 test too, and say so. Also keep the old test's two edits explicit: delete the `tailscale` word, change the `.ts.net` regex to `[a-z0-9-]+\.ts\.net\b`. Add one failing-first assertion for something this plan adds, for example that the README holds the placeholder `<homeserver>.<tailnet>.ts.net`.

4. MEDIUM. G2 and C1 never check that `reasoning_effort: "off"` is a value llama.cpp accepts. Goal 1 says the wrong effort makes every AI move slow. G2 only checks that the string `"off"` is sent. C1 only prints seconds, and has a 20 s soft limit, so a model that is still thinking could pass. Fix: add to C1 the `completion_tokens` and whether the reply has a `reasoning_content` field, for one call with `off` and one with `high`. Say what result counts as "off works". Or make the choice of `off` conditional on that check in the plan.

5. LOW. SAME AS invariants #1 (it has the stronger fix: a caplog gate with a sentinel host in a fake `APIConnectionError`). G6, `llm.py` has "exactly 2 non-comment lines with `LLM_BASE_URL`". This checks line shape, not behaviour. A wrapped definition or a log call that uses `_client.base_url` passes or fails by accident. Fix: also assert that `logger` and `ApiError` calls in `llm.py` contain neither `base_url` nor `BASE_URL`. This is a text scan, but it matches the "never logs it" invariant better.

6. LOW. G6, README rule. "Every line with `groq` lies under `#### Retiring the Groq key`" is unclear about the heading line itself. The README step 6 is a numbered list item, and a `####` heading inside it ends the list. Fix: state that the heading line is exempt, and that the section runs to the next heading of the same or higher level.

7. LOW. G3 says the steps list is exactly 7. The fixture's `docker` stub still writes `GROQ_SECRET_FILE` into `compose-env` (`test_deploy_script.py:76-77`). The plan says the old tests are removed but does not say the fixture is rewritten. Fix: add "the `docker` stub drops `GROQ_SECRET_FILE`, and records only `COMPOSE_FILE`". Without that, G6-style text bans on `tests/` are not met, and `STEP_AWS` and `PSTORE_SECRET` stay as dead names.

9. MEDIUM. Added after cross-check, from invariants #2. G7 checks only that `llm.LLM_BASE_URL` is the closed-port value, so N4 has no behavioural gate. A test that forgets its fake gets a connection error, and an AI turn hides that behind the approved `rank_moves` fallback, so it passes. Fix: an autouse fixture (off when `LLM_LIVE` is set) that replaces `llm._client` with an object whose `chat.completions.create` appends to a counter and raises. Add a gate that runs an AI turn with no fake and asserts the counter is 0 only for tests that opted in. A fake still overrides it. Check which exception types `ai_turn` catches before choosing what the stub raises.

10. LOW. Added after cross-check, from scope #4 and invariants #6. G1 pins `_client.max_retries == 1`. The plan gives an nginx worst-case reason that invariants #6 shows is wrong (`say` loops `LLM_MAX_RETRIES` times). G1 then freezes a number whose stated reason is false, with no measurement. Fix: fix the reason or revert to 3, and change G1 to match. The new fact (a real AI move took 1.6 s) also makes C1's 20 s soft limit very loose. Tighten it, for example fail C1 over 10 s.

8. LOW. Moved tests (`test_llm_call_log.py:316,318`) read `llm.LLM_REASONING_EFFORT` and `llm._client.max_retries` at run time. They pass for any value, so they do not guard the new defaults. G1 does. This is fine, but G2 monkeypatches the three constants to the new literals, so G2 does not show the real defaults reach the call. Fix: none needed if G1 stays. Keep the dependency stated: G1 is the only gate for the defaults.

### scope


1. **Medium.** Design 2 and README step 4. The backend also loads `backend/.env` through `env_file` (`docker-compose.yml:33`). Only `DATABASE_URL` and the new `LLM_BASE_URL` are overridden by `environment:`. The box's `backend/.env` very likely holds `LLM_MODEL=qwen/qwen3.8-27b` or `LLM_REASONING_EFFORT=none`. It may also hold `LLM_MAX_TOKENS`. Those values beat the new defaults. The Qwen defaults in Design 1 would never apply, and a wrong model name or effort could be sent to llama.cpp. The plan only tells the admin to remove `GROQ_API_KEY` from that file, and only as optional cleanup. Fix: add a README step before the merge. It tells the admin to check the box's `backend/.env` for `LLM_MODEL`, `LLM_REASONING_EFFORT`, `LLM_MAX_TOKENS`, `LLM_TIMEOUT` and `LLM_MAX_RETRIES`, and to remove or set them. The check must not print the file (invariant). Use `grep -c` or `grep -o '^[A-Z_]*='` for the names only.

2. **Medium.** Design 4, "Docs". `README.md` has 25 Groq lines: the setup text (lines 25, 36, 54, 66, 85, 92, 95), the env list (168-174), the deploy steps (215, 239), the whole "Groq key in Parameter Store" section (326-396), and the cost notes (413-416). The plan lists no README edit except the new admin steps in section 5. G6 demands that every README `groq` line sits under `#### Retiring the Groq key`. Nothing says how the old section is removed or moved, or how the env list and setup text are rewritten. The README is also where `LLM_BASE_URL` and the dev setup must be documented (AGENTS.md: setup or env var change updates `README.md`). Fix: add a README line to Design 4. List the sections to delete and rewrite: setup, env list, deploy steps, Parameter Store section, cost notes.

3. **Medium.** Design 1 versus dev Compose. In `docker compose up` on homeserver the backend runs in a container with `env_file: backend/.env`. The default `http://127.0.0.1:8080/v1` is then the container itself, and the LLM is not there (SERVER.md: `http://10.0.2.2:8080/v1` from a dev container). The plan gives `.env.example` a commented "dev default" only. It never says that Compose dev needs `LLM_BASE_URL=http://10.0.2.2:8080/v1` in `backend/.env`. It also never says what the `docker-compose.yml` header tells a developer to set. Fix: `.env.example` shows both values (shell dev: default; Compose dev: `10.0.2.2`). The `docker-compose.yml` header says which one to set.

4. **Medium (scope).** (SAME AS invariants #6: the nginx rationale is wrong, since `say` loops up to 3 times, so the worst case stays near 180 s.) Design 1, `SDK_MAX_RETRIES` 3 to 1. The user asked to swap the provider. This changes retry behaviour and the recorded `llm_calls.sdk_max_retries` value, and nothing measures it. The reason given is a worst case against nginx's 60 s read timeout. In the same bullet, `LLM_TIMEOUT` and `LLM_MAX_TOKENS` are left alone "until C1 measures", so the plan is not consistent. G1 also pins the value, which locks in the guess. Fix: leave it at 3 and put the nginx-timeout concern in `BACKLOG.md` or `handoff.md`, or have C1 measure first. If it stays, say that it is a plan-level assumption.

5. **Low (scope).** Extra items beyond the brief. Each adds files, checks or user-facing text:
   - Restoring the Verify-in-Docker commands from `cb1f634` into `docs/project.md`. This is a project-wide command change that has nothing to do with the LLM.
   - Reviving `test_public_repo.py` (R2) with a new IPv4 allow-list and `ts.net` regex.
   - The full policy JSON in the README.
   - The `dockerd --help` and Tailscale docs checks in C5.
   - The "Retiring the Groq key" cleanup list.
   - The GameView wording change (small, and justified).

   Fix: keep the R2 guard and the privacy checks, since the repo is public. Move the Verify-in-Docker restore to its own change, or say it is only needed so this plan can run its own gates on homeserver. Cut the policy JSON to a pointer to the user's existing policy, or mark it optional.

6. **Low.** (SAME AS gates #7 in part: stale test fixtures.) Design 4 names only `test_llm_call_log.py`, `test_move_prompt_shape.py`, `test_machine_readable_move_prompt.py`, `test_deploy_script.py` and `test_ci_deploy_script.py` as test edits. Eleven more test files mention Groq: `test_ai_chat_voice`, `test_connection_isolation`, `test_fk_check_passes_a_locked_session`, `test_llm_call_log_fast_tier`, `test_move_gating`, `test_say_move_indicator` and `test_single_player_ai`, among others. G6 does not scan `backend/tests/`, so these are left stale and silently. Check whether any set `GROQ_API_KEY` or patch `GROQ_BASE_URL` and would break once those names go. Fix: grep them now, list the ones that need edits, and leave the comment-only ones out explicitly.

7. **Low (scope).** Added after cross-check. C1 is now partly done: a pre-build probe ran one real AI move in 1.6 s (legal, chat line present). C1 asks for 3 live calls plus a 20 s and 30 s rule. Fix: cut C1 to the `say`/`explain` calls and the `reasoning_content` check the probe did not cover. Keep one timing line.

DISPUTE gates #2 (in part): its fix runs real `docker compose config` as a CI test and makes CI need docker. That adds scope and a possible skip. `docs/project.md` fails the skip check on any skip. C3 on homeserver is enough for N2. State plainly that it is a manual check.

DISPUTE gates #3 (in part): adding a README placeholder assertion to R2 just to make it fail first is extra scope. R2 is a guard, and the plan already says so. Better to run the revived test on the current tree and fix the allow-list.

DISPUTE gates #4 (in part): running C1 for both `off` and `high` adds live calls to the shared LLM. One `off` call that shows no `reasoning_content` is enough.

DISPUTE invariants #2 (in part): an autouse fixture that raises `AssertionError` in every test is more than N4 needs. The closed port plus G7 is the smallest change. Fix: keep the conftest line and state that a forgotten fake shows up as a fallback, not a failure. Or add the fixture only if `ai_turn` does not catch `AssertionError`.

## Decisions round 1

- invariants #1 + gates #5 (1a): **Applied another way.** Change 1 drops "the backend never logs it": SDK and httpx error text and `ai_turn`'s `logger.exception` are not ours, and logs stay on the box. G6's 2-line shape check goes with it. The API-response claim is real (`llm_unavailable` returns `detail=str(e)`, `sessions_ops.py:357,649`), so new R4 (real SDK errors on a sentinel URL) and C2 (SDK error text) cover it. No caplog gate.
- invariants #2 + gates #9: **Applied.** Autouse `real_llm_guard`: counting stub that raises `APIConnectionError` (one call, no backoff), `pytest.fail` at teardown when the count is above 0. Checked: `ai_turn` catches every `Exception` (`sessions_ops.py:532`). G7 rewritten to show the counter catches a forgotten fake. The closed-port env var goes: the stub stops every call.
- invariants #3: **Applied.** "Nothing new listens" reworded; the tailnet exposure is logged as the user's 2026-12-25 choice ("tailscale serve + ACL", policy set by the user). N1 now names the `autogroup:member` grant too.
- invariants #4: **Applied.** Change 2 adds "never writes the root `.env` and never prints its contents"; G3 bans `.env` in the script's non-comment text (0 today, checked). `<date>` stays until the user's OK.
- invariants #5 + gates #2 (5a): **Applied another way.** C3 is named the only check of N2, manual, on the final `docker-compose.prod.yml`. No docker test in the fast tier: the skip check bars skips, and Verify in Docker on homeserver has no docker.
- invariants #6 + scope #4 + gates #10 (6a): **Applied.** `SDK_MAX_RETRIES` stays 3 (the nginx reason was wrong; the provider swap does not need it). G1 pins 3. The ~3 minute worst case goes to Out of scope. C1 now fails over 10 s.
- invariants #7: **Applied another way.** No new step: C1 keeps one `off` check, C2 the SDK facts, C1 shows A5.
- invariants #8 + gates #1: **Applied.** Confirmed `up -d --no-recreate db` at `deploy.sh:109`. G3 bans `--force-recreate` and `recreate-pending` instead of `recreate`.
- invariants #9 + scope #1: **Applied.** New README step 5, before the merge: `grep -oE` prints only the names of stale `LLM_*` keys in the box's `backend/.env`, never values.
- gates #3: **Applied another way.** The dotted range is gone from the plan body (N3 says it in words). The frozen Review round 1 text quotes the range's network address and `example.ts.net`, and may not be edited, so R2 allows exactly those two. The old test's two edits are now explicit. The failing-first README assertion is rejected: R2 is a guard, and N3 is a "never" (scope dispute agrees).
- gates #4 + scope #7: **Applied another way.** C1 drops the AI-move call (the probe did it) and adds one raw `off` call: `completion_tokens` under 400 and no `reasoning_content` means `off` works. No `high` call: fewer calls on the shared LLM.
- gates #6: **Applied.** `#### Retiring the Groq key` is its own section after the numbered list. G6 defines it as its heading line through the line before the next heading of level 1-4.
- gates #7 + scope #6: **Applied.** The `test_deploy_script.py` stub and fixtures lose `GROQ_SECRET_FILE`, `STEP_AWS`, `PSTORE_SECRET` and the secret dir. Grep of `backend/tests/`: only `test_llm_call_log.py:101,106` use a removed name; the rest name Groq in comments or fake error strings, and stay.
- gates #8: **Rejected.** The finding asks for no change; G1 already is the only gate for the defaults.
- scope #2: **Applied.** Design 4 lists the README parts to rewrite and deletes the Parameter Store section.
- scope #3: **Applied.** `.env.example` and the `docker-compose.yml` header give both dev values; Compose dev sets `LLM_BASE_URL=http://10.0.2.2:8080/v1` in `backend/.env`.
- scope #5: **Rejected.** The Verify-in-Docker restore stays: homeserver has no venv or node, so the gates cannot run without it. The policy text stays: the user's "tailscale serve + ACL" decision needs the exact rule in README. C5's extra checks test commands the README gives. The Retiring list is optional cleanup for "Drop Groq fully". R2 and GameView stay, as the finding agrees.
- Disputes: invariants' and scope's disputes of gates #2, and scope's of gates #3 and #4, are accepted (see above). Scope's dispute of invariants #2 is rejected: `ai_turn` catches every `Exception`, so a closed port alone hides a forgotten fake.

## Review round 2

Three lenses on the round 1 changes, cross-checked. Findings copied as written; `SAME AS` marks show duplicates, decided once.

### invariants

#### Review round 2, lens invariants

Round 1 fixes checked against the plan body: all landed (root `.env` rule in change 2, G3 `.env` ban and `--force-recreate` ban, reworded tailnet exposure, R4, `real_llm_guard`, step 5, `SDK_MAX_RETRIES` 3). No new break found in Design 2, 4, 5 or in the deploy invariants.

1. **Medium.** Invariant change 1 ("never in ... an API response") and R4. R4 passes before the work, and covers only 2 of the 3 error classes the code maps.
   - `llm.py:364` and `:522` catch `APIConnectionError`, `APITimeoutError` and `APIStatusError`. R4 builds only the first two.
   - A third path leaks too: `llm.py:392-393` and `:530-531` turn any other exception into `ValueError(str(e))`. That reaches the API as `llm_bad_response` with `detail=str(e)` (`sessions_ops.py:360,651`). An `httpx.InvalidURL` or `UnsupportedProtocol` on a mistyped `LLM_BASE_URL` puts the URL in its text.
   - Fix: add two cases to R4. One is an `APIStatusError` built on the sentinel request. The other is a fake client that raises a plain exception whose text holds the sentinel URL. Assert 0 `sentinel` in the `detail` of `llm_unavailable` and `llm_bad_response` from `say_move` and `explain`. Move R4 out of "pass before and after" or say it is a guard, not a failing-first gate.

2. **Low.** G7 and `real_llm_guard`. `APIConnectionError` cannot be built with no arguments: it needs `request=`. The plan names the stub's raise but not how to build it (R4 does say `httpx.Request`).
   - Fix: write `APIConnectionError(request=httpx.Request("POST", "http://guard.invalid/v1"))` in Design 1. Check the signature in the venv (C2).

3. **Low.** Design 5 step 4. It says "Create `<DEPLOY_DIR>/.env` with one line". If a root `.env` already exists on the box, Compose already reads it for other `${}` values, and a blind overwrite loses them.
   - Fix: say "add the line; create the file only if absent".

#### Cross-check

SAME AS gates #4 on my #1 (the `APIStatusError` case). My #1 also asks for the generic-exception path.

4. **Medium.** N4 has no failing-first gate. (From gates #1.) G7 uses only the new `real_llm_guard` fixture and today's `llm._client`. Once conftest is committed with the gates, G7 passes at once, because `ai_turn` already catches the stub's `APIConnectionError` and plays the rank-1 move. Done-when says G1-G7 are seen failing first. Fix: call G7 a guard like R2 and drop it from that list, or show the failure by running G7 once with the stub left out of the fixture.

Fact from the coordinator: the full suite (482 tests, with the database) ran under a temporary counting stub, and 0 tests reached `llm._client`. That settles gates #2: no existing test turns red under the guard. The plan should say "none found" in the text, and cite that run.

DISPUTE scope #1: skipping `plans/` for the IPv4 and `.ts.net` checks would let a real tailnet name or address into a public plan file with no gate. `plans/` is in git, so N3 covers it. Keep the two narrow allowed values.

### gates


Round 1 fixes checked and landed: G3 now bans `--force-recreate` and `recreate-pending` (not `recreate`); the fixture cleanup is stated; G6's README section rule is defined; G7 uses a counting stub; G1 pins `max_retries == 3`; C1 fails over 10 s. G1, G2, G3, G4 fail today for missing behaviour and assert numbers. R2's new regex does not match the plan's own placeholders (`<tailnet>.ts.net`, `*.ts.net`), and its allowed match `example.ts.net` is the only real one in `plans/`.

1. **Medium.** G7, and the "G1-G7 seen failing first" rule in Done when. G7 cannot fail for missing behaviour.
   - `real_llm_guard` lives in `conftest.py`, so it is test infrastructure, not part of the `llm.py` change. G7 uses only that fixture, the fakes of `test_single_player_ai.py`, and today's `llm._client` (monkeypatched by the stub).
   - If conftest is committed with the gates (as "gates first" requires), G7 passes at once: today's `ai_turn` catches the stub's `APIConnectionError` (`llm.py:364`, then `sessions_ops.py:532`), the count is 1, and the rank-1 move is played.
   - If conftest is not committed first, G7 fails only with "fixture 'real_llm_guard' not found". AGENTS.md rejects that as a failure reason.
   - Fix: say that G7 is a guard like R2, not failing-first. Put conftest and G7 in the gate commit, and drop G7 from "G1-G7 seen failing first". Or say how the failure for missing behaviour is shown: for example, run G7 once with the fixture's stub left out and show the rank-1 move is played with no failure.

2. **Medium.** Design 1 (conftest), N4. The autouse guard turns every existing test that reaches `llm._client` without a fake red, but the plan never says which.
   - 30 references to `ai_turn`, `/ai-turn` and `request_ai_turn` sit in 4 test files, and many more tests call `say_move` and `explain`. Today a forgotten fake is hidden: the 401 triggers the fallback.
   - If any such test exists, the gate commit (conftest) breaks the suite before any implementation, and R3 ("pass unchanged") is not true for it.
   - Fix: before the freeze, add the guard and run `pytest -q -m "not integration"` once. Then list the tests it fails, or write "none found" in the plan. Also run the integration tier (`test_single_player_ai_db.py`, `test_ai_chat_voice_db.py`).

3. **Low.** G5 says "Services are exactly `[backend]`" and "appears 1 time, in `backend`", and the plan names no parser.
   - PyYAML is in neither `requirements.txt` nor `requirements-dev.txt`, and adding it is a Stop-and-ask item. `docker compose config` is a skip risk, as round 1 settled.
   - Fix: write "raw text: the top-level `services:` block has one 2-space-indented key, `backend:`", with comment lines dropped. Add a regex for the key.

4. **Low.** R4 covers `APIConnectionError` and `APITimeoutError` only. The `llm_unavailable` `detail` also takes `APIStatusError` text (`llm.py:364,522`).
   - That text holds the response body. A 502 or 404 body from `tailscale serve` or a proxy could name the host.
   - Fix: add a third case, an `APIStatusError` built on `httpx.Response(502, request=<sentinel request>)`, and assert 0 `sentinel` in the `TimeoutError` text. C2 already reads that SDK text.
   - SAME AS invariants #1 (it adds the plain-exception path, `llm.py:392-393` to `llm_bad_response`; take its fix). Also R4 sits under "pass before and after", so it is a guard, not a gate: say so.

#### Cross-check

- Finding 2 withdrawn. The main session ran the full suite (482 tests, with the database) under a counting stub on `llm._client`: 0 tests reached it. No existing test goes red, so the gate commit stays green. The plan may record "none found" as that measured fact.
- Finding 1 stands. The same run does not change that G7 passes once conftest is committed.
- DISPUTE scope #1: skipping `plans/` for the IPv4 test would let a tailnet IP into a plan file in the public repo. The old test walked `plans/` for IPv4 (`test_r3_only_allowed_ip_addresses`, cb1f634 lines 57-64, no `plans/` skip) and skipped it only for the name test. The two allow-list entries are the cheaper cost. Only the `ts.net` skip is arguable.
- invariants #2 (build `APIConnectionError(request=...)`) is a fair low for G7. The stub is the gate's own code, so name the construction in Design 1.
- invariants #3 and scope #2: no gate impact.

### scope


Round 1 scope fixes checked: #1 (README step 5, grep -oE names only) landed. #2 (README rewrite list) landed. #3 (both dev values in `.env.example` and the compose header) landed. #4 (`SDK_MAX_RETRIES` stays 3, worst case in Out of scope) landed. #5 (rejected, reasons logged) ok. #6 (tests grep, only `test_llm_call_log.py:101,106`) landed. #7 (C1 cut) landed. G6's groq scan list matches the tree: only `llm.py` (backend), `GameView.jsx:274`, `ci-deploy.sh`, `deploy.sh`, both compose headers, `.env.example`, docs and README still hold the word, and all are covered by Design 1 and 4.

1. **Low.** R2, the allow-list. Scope: special cases that exist only to let the frozen plan text pass.
   - R2 allows the network address of Tailscale's range and the sentinel `example.ts.net` only because the frozen `## Review round 1` quotes them. This adds two odd entries to a public-repo guard.
   - Fix: make R2's IPv4 and `ts.net` checks skip `plans/` and the test file itself (the old test already skipped `plans/` for the name check). Drop the two allowed values. The guard still covers every shipped file.

Cross-check:

DISPUTE gates #2: the fix asks for a pre-freeze full-suite run to list tests the guard turns red. The main session ran the whole suite (482 tests, with the database) with a counting stub on `llm._client`: 0 tests reached it. So the answer is "none found". Fix is one plan line saying that, not new work.

SAME AS invariants #1 and gates #4 (R4 lacks `APIStatusError`): adding 1-2 cases to the existing R4 is small and ties to the invariant change 1 claim. No scope objection. The plain-exception case (`ValueError(str(e))` path) is also fine.

DISPUTE gates #3 (in part): no objection to the raw-text rule, but its alternative of adding PyYAML would be a new dependency. Keep raw text only.

3. **Low.** Added after cross-check, from gates #1. G7 passes once conftest is committed, so it is a guard, not a failing-first gate. Scope: do not add extra machinery to make it fail first. Fix: drop G7 from "G1-G7 seen failing first" and say it is a guard like R2.

2. **Low.** Design 4, `docs/project.md` "Verify-in-Docker commands restored verbatim from `git show cb1f634:docs/project.md`". G6 needs `docs/project.md` to hold 0 `groq`, but nothing says that the restored block was checked for the word or for `.env`/key steps.
   - Fix: add "the restored block is checked against G6 and R2 before it is pasted".

## Decisions round 2

- invariants #1 + gates #4: **Applied another way.** R4 adds the `APIStatusError` case on `httpx.Response(502, request=req)` and is called a guard. The plain-exception case fails today (`ValueError(str(e))` keeps the URL), so it cannot sit in a guard. It becomes new failing-first G8. To make invariant change 1 true whatever text the SDK or a proxy body carries, the two catch-alls and the two transport raises (`llm.py:372,393,523,531`) now pass on only the type name. G8 has a second case: an `APIStatusError` whose text holds the URL. Checked: the frontend never reads `detail`, and no test asserts on that text.
- invariants #2: **Applied.** Design 1 names `APIConnectionError(request=httpx.Request("POST", "http://guard.invalid/v1"))`. C2 checks it and the R4/G8 signatures.
- invariants #3: **Applied.** README step 4 adds the line, creates the file only if absent, and never overwrites it.
- invariants #4 + gates #1 + scope #3: **Applied another way.** G7 stays failing-first. Its first assert is that `llm._client` is not an `openai.OpenAI` in a test with no fake, which fails today. conftest's guard is built with the implementation, not in the gate commit. G7 never names the fixture, so there is no "fixture not found" error. The teardown check moves onto the stub as `check()`, so G7 imports nothing from conftest. One assert, no new machinery.
- gates #2: **Applied.** Design 1 says "none found", citing the main session's 2026-12-25 run: 482 tests, with the database, on origin/main, counting stub on `llm._client`, 0 calls.
- gates #3: **Applied.** G5 is raw text with comments dropped, a regex for the 2-space keys under `services:`, and no YAML parser (PyYAML would be a new dependency).
- scope #1: **Rejected.** `plans/` is in git, and the repo is public, so N3 covers it. The invariants and gates lenses dispute it. The old test walked `plans/` for IPv4. The two narrow allowed values stay.
- scope #2: **Applied.** Design 4: the restored Verify block is checked against G6, R2 and for key or `.env` steps before pasting. Any hit is reworded and logged in `handoff.md`.
- Disputes: invariants' and gates' disputes of scope #1 are accepted. Scope's dispute of gates #2 is accepted. Scope's partial dispute of gates #3 is accepted (raw text only).

## Review round 3

Three lenses on the round 2 changes, cross-checked. No high or medium findings.

### invariants

#### Review round 3, lens invariants

Round 2 fixes checked against the plan body and the code (`llm.py:364-372, 392-393, 522-531`; `sessions_ops.py:355-360, 648-651, 532`; `conftest.py`). All landed: R4 has the `APIStatusError` case and is called a guard; G8 covers the plain-exception and URL-in-text paths and fails today (`ValueError(str(e))` and `TimeoutError(str(e))` keep the text); `APIConnectionError(request=httpx.Request(...))` is named; step 4 says add the line, create only if absent; G7 first assert fails today; "none found" is cited. The catch-all and transport raises named in Design 1 match the real lines. No test asserts on the `detail` text (grep of `backend/tests`: only `.code` and `.status`). `httpx` is not in `requirements.txt` (it comes with `openai`), so the guard adds no dependency; `APIConnectionError(request=None)` already appears in `test_machine_readable_move_prompt.py:644`.

1. **Low.** Invariant change 2 ("`deploy.sh` ... never prints `LLM_BASE_URL`") has no gate. G3's text ban lists `aws `, `GROQ`, `get-parameter`, `--force-recreate`, `recreate-pending`, `tmpfs`, `.env`, but not `LLM_BASE_URL`. A later edit that echoes it in `deploy.sh` would pass every gate, and `deploy.sh` output goes to CI output, which change 1 says never holds it.
   - Fix: add `LLM_BASE_URL` to G3's list of 0-count strings in the script's non-comment text (0 today; the script never names it, since Compose reads it).

#### Cross-check

SAME AS scope #1 (a low I saw and left out): the plan's "whatever text the SDK or a proxy body carries" is wider than the fix; the `ValueError`/`KeyError` branches (`llm.py:373`, `:524`) keep their own text. Take scope's free fix: reword to "the two catch-alls and the two transport raises".

SAME AS gates #1: R4's `APIStatusError` case needs a message with no sentinel (`"Error code: 502"`), else it is not a guard.

DISPUTE scope #2: dropping R4's `APIStatusError` case loses the guard on the SDK's own default text. G8 case 2 uses a custom message that holds the URL. R4 with the gates #1 message covers a different input, so it is not a duplicate. Keep it, with that message.

gates #2 and #3: no invariant impact; agree.

### gates


Round 2 fixes checked against the plan and the code (`llm.py`, `sessions_ops.py`, `conftest.py`, `test_single_player_ai.py`, `docker-compose.prod.yml`). All landed:
- G5 is raw text with no YAML parser.
- G7 opens with an assert that fails today. `llm._client` is a real `openai.OpenAI` (`llm.py:58`) and conftest has no guard.
- G8 fails today. `llm.py:393,531` build `ValueError(str(e))`, and `llm.py:372,523` build `TimeoutError(str(e))`, so both keep the sentinel URL.
- Design 1 names the `APIConnectionError(request=...)` construction.
- "None found" cites the 482-test run.
- R4 is called a guard.

G7 reaches `calls == 1` once the guard exists. The stub raises `APIConnectionError` and `llm.py:364-372` turns that into `TimeoutError` at once. `sessions_ops.py:532` then falls back.

No high or medium findings. Three cheap lows:

1. **Low.** R4, `APIStatusError` case. The plan never says what `message` the test passes, and `APIStatusError` requires one.
   - With a message that holds the sentinel, R4 fails today (`str(e)` keeps it) and is not a guard. It then duplicates G8 case 2.
   - With a message that has no sentinel, it is a true guard.
   - Fix: write `APIStatusError("Error code: 502", response=httpx.Response(502, request=req), body=None)` in R4.

2. **Low.** G5, "the lines between `^services:` and the next unindented line".
   - After the build, `docker-compose.prod.yml` has no unindented line after `services:`. Comments are dropped and the `secrets:` block is gone, so the block runs to end of file.
   - A test that waits for a closing line would fail or loop.
   - Fix: say "or end of file".

3. **Low.** G7, how it gets the fakes. `_ai_game`, `E4_ROW` and `_db` are private helpers of `test_single_player_ai.py`, and G7 sits in `test_llm_provider.py`.
   - Fix: say G7 imports them from `tests.test_single_player_ai`, or builds its own `FakeCursor(fake_session_row(...), last_move_row=...)` from `tests.conftest`.
   - Note (see cross-check below): G7's later asserts (`calls == 1`, `check()` raising) are first exercised after the build. Only the opening assert shows failing-first. That is acceptable, because the opening assert is the missing behaviour.

#### Cross-check

4. **Low.** Added from invariants #1. Invariant change 2 ("`deploy.sh` never prints `LLM_BASE_URL`") has no gate. G3's 0-count text list lacks `LLM_BASE_URL`. Fix: add it (0 today, since `deploy.sh` never names it).

SAME AS scope #2 on my #1: G8 case 2 already covers `APIStatusError` with an exact-text assert. If scope's fix is taken (drop that case from R4), my #1 is moot. Take scope's fix.

No dispute with the other findings. Invariants #1 and scope #1 do not touch gate behaviour.

### scope


Round 2 fixes checked against the plan body: all landed. G8, the R4 `APIStatusError` case, `APIConnectionError(request=...)` in Design 1, README step 4 "create only if absent", G5 raw text, G7 failing-first, the "none found" line, and the restored-Verify check. Checked in code: `llm.py:372,393,523,531` are the four sites named. `frontend/src` has 0 reads of `detail` (it reads `body.error` only, `api.js:34-100`). No backend test asserts on `detail`. The only match-on-text test is `test_notation_tolerant_moves.py:244`, on the content path, which the plan leaves alone. The `detail` change is in scope: invariant change 1 needs it.

1. **Low.** Design 1 (the `detail` bullet) and Decisions round 2 ("true whatever text the SDK or a proxy body carries"). The claim is wider than the fix.
   - The `except (json.JSONDecodeError, KeyError, _BadShapeError, ValueError)` branches (`llm.py:373`, `:524`) set `last_err = e` and still reach `detail=str(e)` (`sessions_ops.py:360,651`). Their texts today are the plan's own or the model's output, so there is no URL leak now. A `ValueError` raised from inside the SDK or httpx would pass through.
   - Fix: say "the two catch-alls and the two transport raises" and no more. Or put `type(e).__name__` in the `detail` there too. The first is free.

2. **Low.** G8 case 2 and R4 `APIStatusError` case. They build the same error on the same path, and both assert 0 `sentinel`. G8 is stricter (exact text), so the R4 case adds nothing.
   - Fix: drop the `APIStatusError` case from R4. Keep `APIConnectionError` and `APITimeoutError` there.
   - SAME AS gates #1 (it is the same gap from the other side). Its fix, a message with no sentinel, also works, but it keeps a guard that G8 now covers. Mine is smaller.

#### Cross-check

- invariants #1: no scope objection. Adding `LLM_BASE_URL` to G3's 0-count list is one word in an existing assert.
- gates #2 and #3: no scope objection. Both are one-line wording fixes.

## Decisions round 3

- invariants #1 + gates #4: **Applied.** G3's 0-count list in the script's non-comment text adds `LLM_BASE_URL` (0 today: Compose reads it, `deploy.sh` never names it).
- scope #1 (invariants cross-check SAME AS): **Applied.** Design 1 now says "no transport or unexpected error text", not "no LLM error text". Extending the type-name rule to the content branches (`llm.py:373`, `:524`) is not trivially safe: they re-raise the original exception, and `test_notation_tolerant_moves.py:244` matches its text. Design 1 states they keep their own text (the plan's messages or model output, no URL today). Decisions round 2's "whatever text" wording is frozen; the body is now the source.
- scope #2 + gates #1 (gates cross-check SAME AS): **Applied** (scope's fix). R4 drops its `APIStatusError` case and keeps `APIConnectionError` and `APITimeoutError`. Invariants' dispute rejected: a directly built `APIStatusError` carries only the message the test writes, never SDK-built text, and after the build G8 case 2 asserts the exact text `APIStatusError` whatever the message.
- gates #2: **Applied.** G5's block runs to the next unindented line, or to end of file when there is none (as after the build).
- gates #3: **Applied.** G7 imports `_ai_game`, `E4_ROW` and `_db` from `tests.test_single_player_ai`, as `test_ai_chat_voice.py:32` already does. The note on G7's later asserts asks for no change.

## Deviation after freeze (2026-12-25): the user's real Tailscale setup

Found after the build, from the user's own setup, which the starting session checked on homeserver. The plan assumed HTTPS on 443 to the MagicDNS name (Design 3, Design 5 steps 1-4, A4, A6, N1, N3). The user set up and tested this instead:

- homeserver: `sudo tailscale serve --bg --tcp=80 tcp://127.0.0.1:8080`, a plain TCP forward, tailnet only, no web handlers, no Funnel. HTTPS was dropped: the TLS handshake failed with no certificate, and `--http` mode answers 404 to a bare-IP request because it routes by Host header.
- Policy (grants): `tag:phonetic-ec2` → `homeserver` on `tcp:80`; `autogroup:member` → `*`; `tagOwners` `{"tag:phonetic-ec2": []}`; `hosts` `homeserver` → the real tailnet IP (a policy `tests` block naming `homeserver` fails until it holds the real IP).
- EC2 joined with a one-off tagged auth key (tagged devices have key expiry off). From EC2, `curl http://<homeserver tailnet IP>/v1/models` returned the model list.
- So `LLM_BASE_URL` is `http://<homeserver tailnet IP>/v1`. No MagicDNS name, no certificate, no container DNS lookup. WireGuard encrypts the hop.

What changed: docs and one compose comment only. README steps 1-4 (serve command, grants text with `tcp:80` and empty `tagOwners`, auth-key join, homeserver key-expiry warning, IP URL, container check without the DNS fix), the `LLM_BASE_URL` env entry, `docs/project.md` Stack and the new invariants N1 and N3 (N3 now: the real URL holds homeserver's tailnet IP, typed only into the box's root `.env`), `docs/architecture.md`, `docs/gotchas.md` (the DNS entry is replaced by a tunnel-down / key-expiry entry), `docker-compose.prod.yml` header comment. N1 and N3 are new in this pull request, so this is not a change to an existing invariant. The two rewrites the user OK'd are untouched. No code assumed HTTPS: `llm.py` reads only `LLM_BASE_URL`. Build review round 2 checks this change.
