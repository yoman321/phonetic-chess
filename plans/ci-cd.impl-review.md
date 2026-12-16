# ci-cd implementation review

1. **low** - `backend/tests/test_ci_workflow.py:100`. A test file added in the gates commit (7716400) changed afterwards (cfd1c98): the `${{` name pattern went from `[A-Z_]+` to `[A-Z0-9_]+`. A changed gate is a finding. It is recorded in the plan as amendment 8, graded, and the new pattern is still anchored and still allows only `vars.<NAME>` under an uppercase key. It is not a loosening that lets an injection through, and the old pattern rejected the plan's own `EC2_INSTANCE_ID`. Smallest fix: none to the code; the pull request must list it as a disclosed gate change.

No other findings. Checked and holding:
- G2-G4 files unchanged since the gates commit.
- Plan steps all built (`ci.yml`, both scripts, `check_skips.py`, README, `docs/project.md`).
- Nothing outside scope changed: compose, Dockerfiles, `nginx.conf` and `schema.sql` are untouched.
- Security: no `secrets.`, no long-lived AWS keys, actions pinned to full SHAs, `id-token: write` only in `deploy`, `${{ }}` only in `env:`, token kept in a 0600 file and never printed, no `.env`, environment, compose config or logs printed.
- Money: no new paid-API call, no model or token-limit change.

## Decisions

1. **Applied.** The pull request body lists the G1 pattern change (`[A-Z_]+` to `[A-Z0-9_]+`, commit cfd1c98, plan amendment 8, graded) as a disclosed gate change. No code change, so Verify is not re-run.
