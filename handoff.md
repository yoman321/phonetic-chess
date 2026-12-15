# Handoff

_Last updated: 2026-12-15 (chore/agent-kit)._

## Current work

The repo moved to the agent kit. `AGENTS.md` and `CLAUDE.md` are the kit's, and `.claude/` now holds its skills (`triage`, `feature`, `investigate`, `project-status`), agents (`planner`, `plan-grader`, `build-reviewer`) and `settings.json`. The project facts that lived in the old `AGENTS.md` (commands, the no-typecheck decision, verify rules) moved to `docs/project.md`, which also fills in Stack, Style and Invariants from `README.md` and `docs/architecture.md`.

The last feature, `plans/notation-tolerant-moves.md`, is built, reviewed and committed on `main` (b864d44 and before). Its five review findings were rejected by the user on 2026-09-21. Nothing from it is open.

Plans written before this change use the old role and status format (`Status: draft | reviewed | frozen`, `[open]` findings, provenance lines). They are history. New plans follow `.claude/skills/feature/SKILL.md`.

## Next step

The user reviews pull request #1 (https://github.com/yoman321/phonetic-chess/pull/1), above all the Invariants list in `docs/project.md`, and merges it. Verify passed on `chore/agent-kit`: 254 backend passed, 11 live-provider skips; 17 frontend passed; lint and build clean.

## Needs the user

- Check the Invariants in `docs/project.md`. They were gathered from `README.md` and `docs/architecture.md`, not stated by the user.
- Open work is in `BACKLOG.md` (local only, gitignored): the sentiment-matching judge and the retry cap both still need a decision.
