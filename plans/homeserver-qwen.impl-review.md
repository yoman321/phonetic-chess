# homeserver-qwen: build review, round 1

Risk high: three lens reviewers (security, gates-plan, rules), cross-checked, then one verifier per file. CONFIRMED findings only below. REJECTED: 2 (security #2, server internals named in public docs: allowed by plan A4 and the public-repo invariant; security #3, `env_file: .env` passes the whole stack env to the backend: plan A10, decision 13, needed so unset tuning values keep their code defaults).

### security

1. **low** `compose.yaml` backend joins the shared `llm` network as `backend`, which has no auth. Another stack joining `llm` with a service named `backend` would clash in Docker DNS. README documents the reach, not the clash. (Rules lens disputed the rename: G3 pins service names. The README line stands.)

### gates-plan

1. **medium** Plan C1 and C2 (compose config check, dev run with a Qwen AI move) are not done; they are required before the PR.
2. **low** `handoff.md` holds an uncommitted change with agent ids. SAME AS rules #4.
3. **low** `.github/workflows/ci.yml` ends with an extra blank line. SAME AS rules #3.

### rules

1. **low** `llm.py:26-29` comment presents old-provider token measurements under the Qwen default.
2. **low** `.env.example:15-16` says to set `LLM_BASE_URL` in the stack env, where compose's `environment:` overrides it.
3. (see gates-plan #3)
4. (see gates-plan #2)
5. **low** `frontend/index.html:23` `twitter:card` is `summary_large_image` with no image tag left.
6. **low** `backend/db.Dockerfile` header does not say `migrate` builds from it.

## Decisions

- security #1: **Fixed** another way: README line naming the clash (the rename would break frozen G3 and `nginx.conf`). Commit: see the "review round 1 fixes" commit.
- gates-plan #1: **Open, blocked on the user.** C1 and C2 need a scratch root env file with `DB_PASSWORD` and `docker compose config`; this session's permission rules blocked both on 2026-12-25. No PR until the user allows them and C2 passes.
- gates-plan #2 / rules #4: **Fixed**: handoff Next step rewritten without agent ids and committed.
- gates-plan #3 / rules #3: **Fixed**: trailing blank line removed.
- rules #1: **Fixed**: comment says the numbers are from the previous model and Qwen is not yet measured over many moves.
- rules #2: **Fixed**: `.env.example` says the line does nothing there and points to `backend/.env`.
- rules #5: **Fixed**: `twitter:card` is now `summary`.
- rules #6: **Fixed**: header names the `migrate` service.
