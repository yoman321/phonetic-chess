# Handoff

_Updated 2026-12-25 (llm-tailscale)._

> **Shelved: `claude-haiku`.** Leave the branch alone.

## Where things stand

Feature `llm-tailscale`, branch `llm-tailscale`, plan `plans/llm-tailscale.md` (frozen 2026-12-25, risk high). The user's words: "now that homeserver can be accessed using a tailscale tunnel, change the groq llm to use the local homeserver llm". Only the AI's LLM calls move, from Groq to homeserver's shared Qwen over Tailscale. Everything else stays on AWS.

User decisions (2026-12-25): the user joins the EC2 box to the tailnet; the admin runs `tailscale serve` on homeserver, and a grants policy lets only `tag:phonetic-ec2` reach it on 443 (plus the user's own `autogroup:member` grant); no API key (placeholder `not-needed`); Groq dropped fully (AI moves fall back to `rank_moves` when the LLM is down). Both invariant rewrites OK'd: "Yes, OK both".

Built:
- `llm.py`: `LLM_BASE_URL` (default `http://127.0.0.1:8080/v1`), `qwen4-35b-a3b`, effort `off`, only `reasoning_effort` sent, no key. Transport and unexpected errors pass only their type name to the API `detail`.
- `conftest.py`: autouse `real_llm_guard`; a test that reaches the real client fails.
- `deploy.sh` makes no AWS call; `ci-deploy.sh` passes no region. `docker-compose.prod.yml` holds only `LLM_BASE_URL: ${LLM_BASE_URL:?...}` from the box's root `.env`.
- Docs: README admin steps, `docs/project.md` invariants, Verify in Docker restored.

Checked: gates G1-G8 seen failing first (33 failed), then Verify in Docker passes (backend 487 passed, 11 allowed skips, skip check ok; frontend 20 tests, lint, build). C1 live calls 1.1-1.4 s; C2 SDK source (openai 1.109.1); C3 real compose config; C4 privacy grep 0; C5 flags and policy keys checked.

Deviation after freeze (plan, last section): the user's real Tailscale setup is a plain TCP forward on tailnet port 80 (`tailscale serve --bg --tcp=80 tcp://127.0.0.1:8080`), so `LLM_BASE_URL` is `http://<homeserver tailnet IP>/v1`, not HTTPS to a MagicDNS name. Docs and one compose comment changed; no code.

## For the user (agents cannot do these)

Before merging, the README section "The LLM over Tailscale (admin, before merging)", steps 1-5: `tailscale serve` on homeserver, the policy, EC2 on the tailnet, `LLM_BASE_URL=http://<homeserver tailnet IP>/v1` in the box's root `.env` with the in-container check, turning off homeserver's node key expiry, and clearing old `LLM_*` keys from the box's `backend/.env`. The EC2-over-Tailscale path was never tested from dev.

## Backlog (BACKLOG.md is gitignored, so listed here too)

- Worst-case wait (~3 min for one `say` when the LLM is sick). Measure before tuning.
- nginx stale backend address after a backend-only recreate (not new).
- Compose dev on homeserver cannot bind 127.0.0.1:8080 (the LLM owns it).
- Old `plans/` and `.claude/` still name the previous provider.
- Rate limiting and open CORS.

## Next step

Build review round 1 running (`83c3179`): security `a212ff78c6c9425fb`, gates-plan `acbde3bf0a5c974ed`, rules `ac1db3018f8040af2`. Then cross-check, verifiers, fix, push, PR.
