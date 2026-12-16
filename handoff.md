# Handoff

_Updated 2026-12-16._

> **Reminder: on or after 2026-12-23** (7 days after the user asked on 2026-12-16), build the `claude-haiku` plan: move the AI from Groq to Claude Haiku 5.5. Branch `claude-haiku`, plan `plans/claude-haiku.md` (frozen, approved). Ask the user before starting.

## Where things stand

- `main` has everything up to PR #6 (the AI's chat memory: `moves.ai_line`, `moves.chat_summary`, `CHAT`, `CHAT_SUMMARY`). Run `backend/schema.sql` on each database before deploying it.
- New branch `claude-haiku`, cut from `main` at ea8e7e6. It holds one thing: the plan `plans/claude-haiku.md`, **frozen 2026-12-16**. No code is written.

## The claude-haiku plan

The user asked (2026-12-16): "create a plan to use claude api for tokens, after 7 days", then "I just need you to plan a feature so that we will move to claude api using haiku". Plan only; nothing built.

What it does: every LLM call (AI move, human tone move, explanation) moves from Groq (`openai` SDK, `qwen/qwen3.8-27b`) to the Claude API with `claude-haiku-5-5`, using the `anthropic` SDK. Groq is removed outright. Thinking off at effort `low`, JSON forced with `output_config.format`, refusals retried like bad replies (up to 3), no schema change. "After 7 days" is read as when it ships (A4), not date logic.

Graded by a fresh `plan-grader`: 1 high, 5 medium, 3 low. All 9 applied (6 another way: nothing installed before the user approves). Plus M1 from the main session (the plan said the sandbox allows `api.anthropic.com`; `.claude/settings.json` denies it).

## User answers

On 2026-12-16 the user answered "Yes, approve all" to Q1-Q3 below (dependency, money including the smoke check, invariant rename). Then they said "no just the planning is needed": do not build in that session. The approvals stand for when the build starts; confirm with the user before starting it.

## Next step

When the user asks to build: follow the plan's "Order of work". The three questions, now approved:

- **Q1, dependency:** add `anthropic` at an exact pin; remove `openai`.
- **Q2, money:** the Claude API becomes a paid service (Groq is free tier today). Estimate about $0.0002 per AI move, about $0.012 per 40-move game, up to 3x with retries. Includes the default model and a small paid smoke check before the PR.
- **Q3, invariant:** the secrets rule in `docs/project.md` swaps `GROQ_API_KEY` for `ANTHROPIC_API_KEY`.

Then follow the plan's "Order of work": install the pin, check every SDK name in its source (step 1 checklist; a miss means amend and re-grade), gates G1-G12 alone in one commit shown failing, build, verify, review, PR.
