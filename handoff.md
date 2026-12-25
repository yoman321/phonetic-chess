# Handoff

_Updated 2026-12-25 (homeserver-qwen, in progress)._

> **Shelved: `claude-haiku`.** The plan to move the AI from Groq to Claude Haiku 5.5 (branch `claude-haiku`, plan `plans/claude-haiku.md`) is shelved. The user chose to run on homeserver with the shared Qwen first (2026-12-25). Leave the branch alone. Haiku waits for the user to bring it back.

## Current work

Feature `homeserver-qwen` on branch `homeserver-qwen` (worktree `.claude/worktrees/homeserver-qwen-04b987`), cut from `origin/main` at a4205a1. Plan `plans/homeserver-qwen.md`, risk high.

Rounds 1 and 2 graded and decided (in the plan). Step: grading round 3, the last (changed parts only). Graders (agentId, lens):
- ae53cb3af685fb61a — invariants → `plans/homeserver-qwen.review-invariants.md`
- a0eeda1acfc2eee66 — gates → `plans/homeserver-qwen.review-gates.md`
- a78b042836ff452d7 — scope → `plans/homeserver-qwen.review-scope.md`

Privacy: the repo is public. Local branches `homeserver-qwen-draft-local` and `homeserver-qwen-draft-local2` hold early plan commits that named the admin user. Never push them. The user may delete them.

Dev override form proven in Compose 2.40.3: `networks: !reset {}` drops the external `llm` network; `ports: !override [...]` and `volumes: !override [...]` replace lists.

Facts measured 2026-12-25 (4 live calls to the shared LLM): Groq's `reasoning_format: "hidden"` → HTTP 500; `reasoning_effort` `off` or `none` alone → 200, no thinking; `chat_template_kwargs.enable_thinking=false` → 200.

Host has no python venv and no node: Verify runs in Docker (`python:3.12-slim`, `node:20-alpine`). Baseline on main: 482 passed, 11 allowed skips; frontend test, lint, build rc 0.

## Next step

Cross-check the round 3 graders, merge into `## Review round 3`, then the planner decides.
