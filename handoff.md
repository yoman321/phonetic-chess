# Handoff

_Last updated: 2026-12-15 (single-player-ai)._

## Current work

Feature `single-player-ai`: a single-player game against the AI. The AI rolls a random mood and picks its move through the same Groq LLM path a human phrase uses.

User's words (2026-12-15): "the game right now only allows for a 2 player game, make it so that there is an option to play single player against the AI, the mood can be random for the AI, add this option in the FE to select, and handle it in the backend".

Decided by the user in chat, 2026-12-15: the AI uses Groq (`pick_move_with_llm`), one paid call per AI move. Their words: "use the same LLM api we're using, which is groq right now free tier".

Branch `single-player-ai` is cut from `chore/agent-kit`, not `main`, because `main` does not have the agent kit yet (pull request #1, https://github.com/yoman321/phonetic-chess/pull/1, is still open). The pull request for this feature targets `chore/agent-kit` so its diff shows only this work.

## Where it stands

Step 2 (plan): the `planner` agent is writing `plans/single-player-ai.md`.

## Next step

Grade the plan with a fresh `plan-grader`, then decide its findings, then gates.

## Needs the user

- Pull request #1 is still open (agent kit). Its Invariants list needs the user's check.
