# The AI talks like a person

_Status: draft 2026-12-15._ Asked by the user, 2026-12-15, right after `plans/single-player-ai.md` shipped: "just added AI gampley, but now we also need to change how the AI speak. What I want is not like giving orders type of text, but like more of a day to day conversion a person could have". Branch `ai-chat-voice`, cut from `single-player-ai`.

## Goal

1. **The AI's chat bubble is one bare word.** `ai_turn` sends its mood (`"confident"`) as the `move` event's `text` (`sessions_ops.py:522-526`). It reads like a label, not a person. The user wants a short, casual line, the way people chat across a board: in the AI's mood, reacting to the game. No orders, no move names, no jargon.
2. **It must not cost more calls.** Every AI move is already one paid Groq call. The line has to come from that same call.
3. **A human's `say` must not change.** Its prompt bytes are pinned by existing tests and drive every two-player game.

**Done when** every AI move picked by Groq shows a casual line of 1-140 characters from the same call, or its mood word when the model gave no usable line. A human's `say` is unchanged. An AI turn still makes at most `LLM_MAX_RETRIES` (3) calls. G1-G7 pass, and Verify passes.

## Design

### 1. One more JSON field, in an AI-only prompt (`backend/controller_operations/llm.py`)

- **Shared mood map.** Move the `MAP:` and `SHIFT:` lines of `build_move_prompt` (`llm.py:151-154`) into one constant `_MOOD_MAP`, used by both builders. Why: the AI maps moods to moves exactly as a human's phrase does, and one copy cannot drift. Existing tests pin the human bytes (`test_notation_tolerant_moves.py:278`, `test_machine_readable_move_prompt.py`).
- **`build_ai_move_prompt(mood, fen, candidates, prior_tone_summary="", last_move=None)`** returns `(system, user)`. The user message is the human one's JSON shape: keys `TONE, LAST, MSG, FEN, CAND, RULE`, with `MSG` = the mood and `RULE` = `"choose CAND; leave it only if none fits MSG; tone_summary and say nonempty"`. The system message:
  ```
  ROLE: you are a chess player feeling MSG. Pick a move that expresses MSG, read against the running TONE, and say one line to your opponent.
  <_MOOD_MAP>
  SAY: everyday chat across the board, like a friend. One short sentence, under 20 words, in MSG's mood, reacting to LAST or the game. No moves, squares or notation. No orders, no advice.
  OUT: JSON only, no prose.
       {"uci":"<legal uci>","tone_summary":"<=2 sentences, TONE folded with MSG>","say":"<one casual line>"}
  ```
  Wording may be tuned while building. G7 pins what must hold.
- **`_pick_move_from_messages(..., normalize=None, say_key=None, client=None, sleeper=None)`.** With `say_key` set, a successful attempt returns `(uci, tone_summary, parsed.get(say_key))`. Without it, the return stays `(uci, tone_summary)`, because `pick_move_with_llm` and `plans/machine-readable-move-prompt/run.py:184` unpack two. The say value never raises and never triggers a retry. Validation, retry, backoff and `CallLog` writes are unchanged.
- **`pick_ai_move_with_llm(mood, fen, candidates, prior_tone_summary="", last_move=None, valid_ucis=None, on_retry=None, log=None, normalize=None, _client_override=None, _sleeper=None)`** mirrors `pick_move_with_llm`: build with `build_ai_move_prompt`, call the loop with `say_key="say"`, and return `(uci, tone_summary, _clean_say(raw_say))`.
- **`_clean_say(value)`** and **`AI_SAY_MAX_CHARS = 140`**. Not a `str` → `None`. Collapse all whitespace runs to one space and strip. Strip one pair of wrapping `"` or `“ ”`, then strip again. Empty → `None`. Longer than 140: keep the first 139 characters, cut back to the last space in them if there is one, strip, and add `…` (U+2026). The result is never over 140. Why 140: a 20-word line is about 100-120 characters, so the cap is a guard, not the target. It keeps a runaway answer to about three lines in a bubble.

`pick_move_with_llm`, `build_move_prompt` and `explain_move_with_llm` do not change.

### 2. `ai_turn` uses it (`backend/controller_operations/sessions_ops.py`)

- Import `pick_ai_move_with_llm` and call it in place of `pick_move_with_llm` (`:471`), with the same arguments. It unpacks `chosen_uci, tone_summary, say`. The fallback (`:484`) also sets `say = None`; nothing else about it changes.
- Payload: when `mood is not None`, `text` = `say or mood`. `tone_summary` and `priorTone` are unchanged. The key set does not change.
- **No usable line → the mood word, no retry.** The move is legal and paid for. A retry would buy a cosmetic field with a second paid call, and could lose the good move to a worse answer. The mood is true data about this move, not a guess.
- **Storage.** `moves.player_text` and `CallLog.player_text` stay the mood. Why: the mood is the message the move was chosen to express. The line is a side output of the same call. The "?" card (`explain_move_with_llm`, unchanged) explains the move from the mood, which is the honest reason. The line is kept, verbatim, in the ok attempt's `llm_call_attempts.raw_content`, which already stores the whole reply. No schema change.

### 3. `say_move` is kept apart

`say_move` keeps calling `pick_move_with_llm` (`:341`). It never calls the AI entry point, and its prompt has no `say` field. The separation is by function, not by a flag, so a human request cannot reach the AI prompt.

### 4. Frontend: no change

`GameView.jsx` `onMove` (`:183-185`) already shows any opponent `text` as a bubble, rendered as escaped text (`Chatbox.jsx:98`) that wraps (`.msg` `max-width: 85%`). "Move: …" with "?" still appears. No frontend gate: it would pass before the change.

### 5. Docs

`docs/architecture.md`: the AI move section and the `move` event ("An AI move's `text` is its chat line, or its mood when the model gave none"). `docs/project.md`: add one invariant (adding is allowed): "An AI chat line comes from the AI's one move call, is at most 140 characters, and never causes a retry or an extra call." Out-of-scope items go to `BACKLOG.md`.

## Invariants this keeps

- **Every move is legal.** The UCI is checked against the full legal set as today. The say field plays no part. The fallback is unchanged.
- **A missing value stays null.** Fallback moves keep NULL tone and context. A missing line is stored nowhere.
- **`LLM_MAX_RETRIES` is capped at 3.** The say field never retries, so an AI turn makes at most 3 calls.
- **`LLM_MAX_TOKENS` default stays 400.** Replies measure 84-102 visible tokens; a line adds about 25.
- **Call-log writes can fail without changing the move.** `_persist_call_log` is unchanged. Fallback moves write no `llm_calls` row.
- **Explanation context.** AI LLM moves keep `player_text` = mood, `pre_move_fen`, `prior_tone`. No backfill.
- **The game never reads analysis tables.** The line comes from the call's return value.
- **Secrets.** The `ai:` token is never in a prompt, payload or log.
- **One AI move per ply.** The lock and turn re-check are untouched.

## Gates

All fast tier (no SQL changes), in new `backend/tests/test_ai_chat_voice.py`. Each sets `llm._client` to a recording fake (as `test_single_player_ai.py:250-274`, with `LLM_BACKOFF_BASE = 0`, `LLM_MAX_RETRIES = 3`) or patches both entry points, so none can reach Groq even before the change. Position `AFTER_E4`, last move `E4_ROW` (tone `"eager"`), as in `test_single_player_ai.py`. The mood is read back from the request's `MSG`.

- **G1 — the line goes to the chat, and only there.** Reply `{"uci":"e7e5","tone_summary":"t","say":"Ha, straight down the middle. Fine, I'll meet you there."}`. Asserts: `client.calls == 1`; 1 `move` event; its `text` is that exact line; its key set is exactly `{fen, pgn, status, ply, uci, san, evalCp, text, tone_summary, priorTone}` (10). `INSERT INTO moves` params: `player_text` = mood, `pre_move_fen` = `AFTER_E4`, `prior_tone` = `"eager"`. 1 `llm_calls` insert with `player_text` = mood. 1 `llm_call_attempts` row whose `raw_content` equals the fake's exact reply. The line is in no `moves` or `llm_calls` param. No request message contains the `ai:` token.
- **G2 — the line is cleaned before it is sent.** Reply say `'  "Well,\n   well."  '` → `text == "Well, well."`. Reply say `"so " * 100` → `len(text) <= 140`, `text` ends with `"…"`, and the character before `"…"` is not a space.
- **G3 — `_clean_say`, by table.** `llm.AI_SAY_MAX_CHARS == 140`. `None`, `42`, `["hi"]`, `""`, `"   "`, `'""'` → `None`. `"  Nice   one,\n friend. "` → `"Nice one, friend."`. `"“Well played.”"` → `"Well played."`. `"a" * 140` → unchanged. `"a" * 141` → `"a" * 139 + "…"`, length 140. `"x" * 300` → length 140. `"word " * 60` → length ≤ 140, ends `"…"`, and `result[:-1]` is a prefix of `"word " * 60` ending at a word end.
- **G4 — no usable line: the mood, one call, no retry.** Parametrized over say missing, `""`, `"   "`, `null`, `42`, `["hi"]`, with `uci` `"e7e5"`. Asserts: the request's system message contains `"say"`; `client.calls == 1`; 0 `thinking` events with `status == "retrying"`; `text` == mood; `uci == "e7e5"`.
- **G5 — the retry cap holds.** (a) Replies: illegal `e2e5` with a good say, then `"not json"`, then legal `e7e5` with say `""`. Asserts `client.calls == 3`, `text` == mood, `uci == "e7e5"`. (b) Three illegal replies, each with say `"gotcha"`. Asserts `client.calls == 3`; `uci == rank_moves(board)[0][0]`; no `text` key; `INSERT INTO moves` params 4-7 all `None`; 0 `llm_call` inserts; `"gotcha"` in no payload. Both assert the first request's system message contains `"say"`.
- **G6 — the two paths stay apart.** Spies on `sessions_ops.pick_move_with_llm` and `sessions_ops.pick_ai_move_with_llm`. `ai_turn` → AI spy 1 call, human spy 0. `say_move(..., "attack", "wtok")` on a two-player game → human spy 1, AI spy 0, payload `text == "attack"`.
- **G7 — the AI prompt.** For the 20 frozen cases of `test_machine_readable_move_prompt.py`, with each `AI_MOODS` word as the mood: `json.loads(user)` keys equal the human builder's key set (6); `MSG` == mood; `"say"`, `"uci"` and `"tone_summary"` are in the system message; `_MOOD_MAP` is in both builders' system messages verbatim; `"say"` is not in `build_move_prompt`'s system message; `intent` and `rationale` are in neither AI message. `pick_ai_move_with_llm` sends exactly `build_ai_move_prompt`'s bytes, with `max_tokens == 400`. `pick_ai_move_with_llm` holds no f-string and no string constant over 60 characters (the AST check of `test_machine_readable_move_prompt.py:126`).

**Stubs for the gate commit,** each commented "stub for the ai-chat-voice gates": `llm.AI_SAY_MAX_CHARS = 0`, `llm._MOOD_MAP = ""`, `llm._clean_say` returns `None`, `llm.build_ai_move_prompt` returns `("", "")`, `llm.pick_ai_move_with_llm` raises `NotImplementedError`, and `sessions_ops` imports it unused.

**Existing tests that move to the new spec in the same commit:** `test_single_player_ai.py` G5 and G8's control patch `pick_ai_move_with_llm` with a 3-tuple `("e7e5", "a tone", "a line")` and patch `pick_move_with_llm` with a spy asserted at 0 calls; G5 expects `text == "a line"`. G6's `_failing_llm` patches `pick_ai_move_with_llm`. `test_single_player_ai_db.py` G13's `_parked` patches `pick_ai_move_with_llm` and returns a 3-tuple. `conftest.no_llm` also spies `pick_ai_move_with_llm`, returning `("e2e4", "tone", None)`, into the same list.

## Assumptions

- A1. The JSON key is `say`. The cap is 140 characters, and `…` counts as one.
- A2. A missing or unusable line shows the mood word. No retry.
- A3. `player_text` stays the mood, so the "?" card explains the mood, as today.
- A4. The AI reacts to the opponent's last move and the running tone. The tone already folds in the human's last phrase. It does not see the human's exact words.
- A5. Each AI call grows by about 55 input and 25 output tokens. Still one call per AI move. No setting changes.
- A6. The fallback engine move keeps no chat line, as today.
- A7. No server filter for chess notation in the line. The prompt asks; a word filter would misfire on ordinary talk.

## Out of scope

To `BACKLOG.md`: a chat line on fallback moves; a column for the line in `moves` or `llm_calls`; the AI replying to the human's exact words; chat history surviving a reload; measuring line quality with real Groq (a paid run, needs the user).

## Order of work

1. Stubs, G1-G7, and the moved tests. Run them, show each failing for missing behavior. Commit alone.
2. `llm.py`: `_MOOD_MAP`, `build_ai_move_prompt`, `say_key`, `_clean_say`, `pick_ai_move_with_llm`. Commit.
3. `sessions_ops.ai_turn`: the new call and `text = say or mood`. Commit.
4. Docs (Design 5), `BACKLOG.md`, `handoff.md`. Commit.
5. Verify (`docs/project.md`).

## Review

1. **Medium** — "Existing tests that move to the new spec" (line 78). `test_single_player_ai.py` G6 (`_failing_llm`) and `test_single_player_ai_db.py` G13 (`_parked`) are moved to patch only `pick_ai_move_with_llm`. In the gate commit `ai_turn` still calls the unpatched `pick_move_with_llm` on the real `llm._client`. With a real `GROQ_API_KEY` in `backend/.env` that is a paid call, and the run can hang or pass for the wrong reason. The new gates are protected (line 66); these two are not. Fix: in G6 and G13 also patch `pick_move_with_llm` with a spy that raises `AssertionError`, as already planned for G5 and G8.
2. **Low** — Gates, line 78. `_recording_llm` in `test_single_player_ai.py` is shared by G4 (`say_move`, must keep patching `pick_move_with_llm`) and G5/G8 (`ai_turn`). The plan does not say how the helper changes. Fix: say that G4 keeps `_recording_llm` as is and G5/G8 get a new AI-side helper that returns a 3-tuple.
3. **Low** — G7. "`_MOOD_MAP` is in both builders' system messages verbatim" passes with the stub `_MOOD_MAP = ""`, because the empty string is in every string. Other G7 lines still fail, but this line proves nothing. Fix: also assert `llm._MOOD_MAP.startswith("MAP:")` and that it is in `EXPECTED_PROMPT[0]` of `test_notation_tolerant_moves.py`.
4. **Low** — Done when / Gates. The user's real ask is the voice: casual, no orders, no move names. No gate checks it. G7 only checks that the word "say" is in the prompt. A7 admits there is no filter, and the paid quality run is out of scope. Fix: add a G7 line that the system message contains the SAY clauses "No moves, squares or notation" and "No orders". Then list "voice quality unmeasured, needs a paid run" under still-open in the pull request.
5. **Low** — Design 2, Storage / A3. The bubble shows the line while "Move: …" and the "?" card explain the mood word. A user will see the two differ. The plan logs this as an assumption, which is enough. Fix: copy A3 into the pull request's open list.
6. **Low** — Header. The branch is cut from `single-player-ai`, not `main` (the `feature` skill, step 1). The plan does not say which base the pull request targets. Fix: state the base (the `single-player-ai` branch, or `chore/agent-kit` if it is still stacked) so the diff shows only this work.
