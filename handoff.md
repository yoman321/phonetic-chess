# Handoff

_Last updated: 2026-12-15 (ai-chat-voice, change 1)._

## Current work

Feature `ai-chat-voice`, pull request #3 (https://github.com/yoman321/phonetic-chess/pull/3, base `single-player-ai`). Plan: `plans/ai-chat-voice.md` (frozen, change 1).

User's words (2026-12-15): "just added AI gampley, but now we also need to change how the AI speak. What I want is not like giving orders type of text, but like more of a day to day conversion a person could have". Then, after a first try: "I meant as the ai need to be able to have a normal conversation, for for example if I go hi, the answer be sometehing like hi back, how are you doing".

How it works: `ai_turn` calls `llm.pick_ai_move_with_llm`. Its prompt (`build_ai_move_prompt`) asks for one more JSON field, `say`, in the same Groq call that picks the move. No extra paid call. Change 1: the prompt's `HEARD` field carries the human's own typed words from the move just before the AI's ply (`moves.player_text`, via `select_last_move`, cut to 280 characters). The SAY clause tells the model to answer them like a person. `_clean_say` caps the line at 140 characters. The `move` event's `text` is the line, or the mood if the line is missing. A human's `say_move` keeps `pick_move_with_llm` and its prompt, byte for byte.

Branch `ai-chat-voice` is cut from `single-player-ai`, whose pull request is still open against `chore/agent-kit`.

## Where it stands

First build: plan, grade (1 medium, 5 low), decisions (all applied), gates G1-G7 (commit e7ab10d), build, build review (no findings), live check (5 AI lines, all casual, none answered the human's words, which led to change 1).

Change 1: plan amended, graded (2 low), decided (both applied), gates G8-G12 seen failing first (commit ef5732f), built. Verify passed: backend 302 passed, 11 skips (all live-provider; G12 ran on Postgres); frontend 20 passed; lint and build clean. Typecheck and backend lint do not exist (`docs/project.md`).

Live check of change 1, 2026-12-15, real Groq (free tier, per the user: "the ai call are free since i'm on the free tier, try the ai with a real conversation"), test database, session `cwvapihr`. 8 typed messages as white, 8 AI replies, all first try, 0 fallbacks, 48-61 output tokens each. The AI answered every message on topic:
- "hi" → "Hey! Right back at you." (greets back, but no "how are you")
- "how's your day going?" → (sad) "Just a bit down today, honestly. But I'm okay."
- "do you play chess a lot?" → (bold) "I'm into it. Here, let's make it interesting."
- "what do you like to do when you're not playing?" → (confident) "I usually just paint. Keeps me calm between games."
- "just got back from work, pretty tired" → (cautious) "Hey, you look exhausted. Let's just chill for a bit."
- "I think I'm making mistakes already lol" → (aggressive) "Forget the mistakes, let's just break things."
- "any plans for the weekend?" → (aggressive) "Gonna hit the gym hard. You're up for that?"
- "nice talking to you, good game!" → (cautious) "Glad you enjoyed it. I'm just going to keep my head down here."

Weak spots: the mood is re-rolled every move (A1), so the AI swings sad → bold → aggressive → cautious, and the last line ignores the goodbye. It has no memory of its own earlier lines.

## Next step

Build review of change 1 had no findings; pushed and pull request #3 updated. The user decides whether the AI keeps one mood per game (or lets it drift) instead of a new random mood each move, then reviews #3. The test database, backend and `npm run dev` may still be running from the live check.

## Needs the user

- Pull requests for `chore/agent-kit` (#1) and `single-player-ai` are still open. Merge order: #1, then `single-player-ai`, then #3.
- Multi-turn memory (the AI remembering its own earlier lines) needs a schema change: a user decision.
- Known gap (A3 in the plan): the bubble shows the line, but "?" explains the mood word.
