# Handoff

_Last updated: 2026-12-15 (ai-chat-voice, change 3)._

## Current work

Feature `ai-chat-voice`, pull request #3 (https://github.com/yoman321/phonetic-chess/pull/3, base `single-player-ai`). Plan: `plans/ai-chat-voice.md` (frozen, change 3).

User's words (2026-12-15): "just added AI gampley, but now we also need to change how the AI speak. What I want is not like giving orders type of text, but like more of a day to day conversion a person could have". Then, after a first try: "I meant as the ai need to be able to have a normal conversation, for for example if I go hi, the answer be sometehing like hi back, how are you doing". Asked "Should the AI keep one mood for the whole game?", the user said: "Yes, one mood". Then, on "hi" not getting "how are you": "fix that, is it because the model is too small?"

How it works: `ai_turn` calls `llm.pick_ai_move_with_llm`. Its prompt (`build_ai_move_prompt`) asks for one more JSON field, `say`, in the same Groq call that picks the move. No extra paid call. Change 1: the prompt's `HEARD` field carries the human's own typed words from the move just before the AI's ply (`moves.player_text`, via `select_last_move`, cut to 280 characters). The SAY clause tells the model to answer them like a person. Change 2: the AI keeps one mood per game, `sessions_ops.ai_mood(sid)`, from the SHA-256 of the session id (no storage; same after a restart or fallback). `_clean_say` caps the line at 140 characters. The `move` event's `text` is the line, or the mood if the line is missing. A human's `say_move` keeps `pick_move_with_llm` and its prompt, byte for byte.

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

Weak spots it showed: the mood was re-rolled every move (A1), so the AI swung sad → bold → aggressive → cautious, which led to change 2; the last line ignored the goodbye; no memory of its own earlier lines.

Change 2: plan amended, graded (3 low), decided (all applied), gates G13-G14 seen failing first (commit 4bc1963), built. Verify passed: backend 304 passed, 11 skips (all live-provider); frontend 20 passed; lint and build clean.
Build review of change 2: no findings. Pushed.

Live check of change 2, session `u70i9jxs` (mood `playful` by `ai_mood`), same 8 messages, 8 AI replies, all first try, all `playful`:
- "hi" → "Hey! Let's mix it up a bit."
- "how's your day going?" → "Pretty good! Just here to have some fun."
- "do you play chess a lot?" → "I play when I'm bored. You?"
- "what do you like to do…?" → "I like to cause chaos. Watch this."
- "pretty tired" → "Glad you're back. Let's keep it chill for now."
- "making mistakes already lol" → "Glad to see we're both improvising! Keep it coming."
- "plans for the weekend?" → "Just chilling, maybe a board game night. You?"
- "good game!" → "Gg! Don't let the dust settle too fast."
Still weak then: "hi" got a greeting but not "how are you"; no memory of its own lines.

Change 3: an experiment against real Groq (`plans/ai-chat-voice/say-prompt-experiment.md`) showed the prompt, not model size, was the cause: lines asking how the player is, current prompt 0/18, clearer SAY clause 12/18, `openai/gpt-oss-120b` with the old prompt 3/18. The SAY clause and OUT placeholder now use the tested wording ("reply to it first … then keep the chat going … MSG only colors your tone"). No model change. Plan amended, graded (1 medium, 2 low), decided (all applied), gates G15-G16 seen failing first, built. Verify passed: backend 306 passed, 11 skips (all live-provider); frontend 20 passed; lint and build clean.
Build review of change 3: no findings. Pushed. E3 live check (12 "hi" calls through `pick_ai_move_with_llm`, free-tier key, per the user's own chat words): 9/12 lines ask how the player is (pass line 7/12; old prompt 0/12); 12/12 contain "?". The 3 misses were aggressive ×2 and confident ×1 ("Ready to crush it? Let's go."). Sample: sad, "hi. i'm actually feeling a bit down today. how are you?".

## Next step

The user tries it in the browser, then reviews #3. The test database, backend (real key) and `npm run dev` were left running for that.

## Needs the user

- Pull requests for `chore/agent-kit` (#1) and `single-player-ai` are still open. Merge order: #1, then `single-player-ai`, then #3.
- Multi-turn memory (the AI remembering its own earlier lines) needs a schema change: a user decision.
- Known gap (A3 in the plan): the bubble shows the line, but "?" explains the mood word.
