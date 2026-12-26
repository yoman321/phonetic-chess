# Handoff

_Updated 2026-12-25 (per-app-llm-network)._

> **Shelved: `claude-haiku`.** The plan to move the AI to Claude Haiku 5.5 (branch `claude-haiku`, plan `plans/claude-haiku.md`) is shelved. Leave the branch alone.

## Where things stand

Feature `per-app-llm-network`, branch `claude/per-app-llm-network-8f4f26`, plan `plans/per-app-llm-network.md` (frozen, risk high, 3 grading rounds). The user approved the three rule changes and the key handling (2026-12-25).

The `apps` user is gone on homeserver. The deployed stack runs as root through `sudo deploy-app` from `/srv/stacks/phonetic-chess`. What changed here:
- `compose.yaml`: the backend joins the external network `llm-phonetic-chess` (fixed `name:`), not the shared `llm`. `LLM_API_KEY: ${LLM_API_KEY:?...}`: `up` refuses to start without the key. URL stays `http://llm:8080/v1`.
- `compose.dev.yaml`: header only; it still drops every network. A dev run needs dev's own `LLM_API_KEY` in the repo-root `.env`.
- `.env.example`: `LLM_API_KEY=` is a required line.
- `llm.py`: comments only. It already sent the key as `Authorization: Bearer`.
- Docs: README (dev run, env vars, Deployment and one-time setup as root), `docs/architecture.md`, `docs/project.md` (three invariants rewritten, Stack, Databases), `docs/gotchas.md`.
- Tests: G1-G3 in `test_compose_files.py`, G4 in `test_secrets_stay_server_side.py`, G5-G7 in new `test_no_apps_user.py`, R6 in `test_llm_provider.py`.

The server side (network, key file, `/srv/stacks`, template, deploy-app) is a separate session in the `homeserver-pipeline` repo. Shared names: `/srv/stacks/<name>`, `llm-<name>`, alias `llm`, `LLM_API_KEY`.

On 2026-12-25 the shared LLM did not check keys yet (a keyless POST of `{}` gave 400, not 401).

Verify passed in Docker (backend 474 passed, 11 allowed skips; frontend test, lint, build).

Build review: round 1 (`plans/per-app-llm-network.impl-review.md`, 2 mediums and 5 lows, all fixed or rejected with reason) and round 2 (`plans/per-app-llm-network.impl-review.r2.md`, 2 lows, fixed). The loop stopped: round 2 had no medium or high.

## In progress

C4 dev run done (2026-12-25, project `pc-netkey-dev`, throwaway key): Qwen's AI move e7e5 on ply 2, `outcome = 'ok'`, matches the played move, legal, 1 attempt; torn down with `down -v` on that project only. Dev's own `phonetic-chess-dev_db_data` is untouched. Checks C1-C3 (compose config facts with scratch values, missing key stops `up`, does the LLM check keys) are not done: the session's permission check stopped that command, and it waits for the user's OK. Verify passed again on the last code commit.

## For the user (agents cannot do these)

Before merging: the C7 list in the plan and the pull request (the admin account confirms the network, this app's key, the stack `.env`, and the data folder). After merge: README → Deployment → One-time setup.

## Backlog (BACKLOG.md is gitignored, so listed here too)

- A startup check that the LLM key works. A wrong (not missing) key still makes every AI move fall back to the engine; only README step 7 catches it.
- A backend health route that checks the database, for a deeper deploy-watch check.
- `frontend/public/og-image.png` still shows the retired host; re-render from the SVG or delete it.
- Old `plans/` files and `.claude/` agent settings still name the previous provider.
- Rate limiting and open CORS.

## Next step

The pull request is open. Run C1-C3 once the user allows it and add the output to the pull request body. Then the admin account works through the C7 list before the merge.
