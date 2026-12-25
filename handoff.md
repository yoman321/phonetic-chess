# Handoff

_Updated 2026-12-25 (homeserver-qwen, in progress)._

> **Shelved: `claude-haiku`.** The plan to move the AI from Groq to Claude Haiku 5.5 (branch `claude-haiku`, plan `plans/claude-haiku.md`) is shelved. The user chose to run on homeserver with the shared Qwen first (2026-12-25). Leave the branch alone. Haiku waits for the user to bring it back.

## Current work

Feature `homeserver-qwen` on branch `homeserver-qwen` (worktree `.claude/worktrees/homeserver-qwen-04b987`), cut from `origin/main` at a4205a1. Plan `plans/homeserver-qwen.md`, risk high.

Step: grading round 1. Graders (agentId, lens):
- a23d45c5bbd221b42 — invariants → `plans/homeserver-qwen.review-invariants.md`
- a054088aaa27e59d4 — gates → `plans/homeserver-qwen.review-gates.md`
- a611432beea80f1ee — scope → `plans/homeserver-qwen.review-scope.md`

Facts measured 2026-12-25 (4 live calls to the shared LLM): Groq's `reasoning_format: "hidden"` → HTTP 500; `reasoning_effort` `off` or `none` alone → 200, no thinking; `chat_template_kwargs.enable_thinking=false` → 200.

Host has no python venv and no node: Verify runs in Docker (`python:3.12-slim`, `node:20-alpine`). Baseline on main: 482 passed, 11 allowed skips; frontend test, lint, build rc 0.

## Next step

Cross-check the three graders, merge into `## Review round 1`, then the planner decides.
