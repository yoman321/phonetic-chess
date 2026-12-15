# Single player against the AI

_Status: frozen 2026-12-15._ Asked by the user, 2026-12-15: "the game right now only allows for a 2 player game, make it so that there is an option to play single player against the AI, the mood can be random for the AI, add this option in the FE to select, and handle it in the backend". Decided in chat the same day: the AI moves through `pick_move_with_llm`, with a random mood as its message: "use the same LLM api we're using, which is groq right now free tier". One paid Groq call per AI move is approved.

## Goal

1. **No way to play alone.** Every game needs a second person with the share link.
2. **The AI must move on its turn.** It moves after the human's move commits, and first when the human picks black. A Groq outage never stalls it: the fallback (Design 2 step 5) still plays a legal move. Any other failure of a background turn (a database error, a crash or restart mid-turn) is logged and leaves the AI's ply unplayed until the human's socket reconnects or the page reloads; that join sends the nudge, which schedules the turn again (A5).
3. **The human must see what the AI is doing.** Its mood as a chat line, dots while it thinks, and no "waiting for opponent" or share link.
4. **`game_over` returns 500, not 409** (`BACKLOG.md`). AI games end far more often, so the broken path becomes common.

**Done when** a human can pick "Play the AI" and a colour, enter the game at once, and play to the end. Every AI move is legal and shows its mood. A failed LLM call still yields a legal move. G1-G16 pass, and Verify passes.

## Design

### 1. Recording the AI seat: a server-held token, no schema change

The AI's colour gets a token like a human's: `"ai:" + secrets.token_urlsafe(24)` (`helpers.new_ai_token()`, `AI_TOKEN_PREFIX = "ai:"`). Why a token and not a column:
- `schema.sql` stays untouched. A new column is neither a table nor an index, so it would need the invariant question. It would also need a hand migration on the live database.
- Both seats are full, so the code that exists already behaves right. `join_session` gives a third visitor `session_full`. `both_joined` is true. The move paths pass their "both joined" check. `explain_move` accepts only the human, because the AI token is never sent anywhere.
- No collision is possible. `token_urlsafe` uses only `[A-Za-z0-9_-]`, so no human token contains `:`.

`helpers.ai_color(row)` returns `"white"`, `"black"` or `None` from a row's two tokens. Strings, not `chess.WHITE/BLACK`, because `chess.BLACK` is `False` and a truthiness test would read a black AI as "no AI".

- `create_session(db, requested_color, opponent=None)`: `opponent` in `(None, "human")` keeps today's path. `"ai"` puts a new AI token in the other colour. Anything else raises `ApiError("bad_opponent", 400)`. The response adds `aiColor` (`"white"`, `"black"` or `null`). The create step starts no AI move. The human is not in the room yet (see 2).
- `queries/sessions.insert_session(cur, sid, fen, color, token, other_token=None)` writes both token columns.
- `select_session_summary` adds `CASE WHEN s.white_token LIKE %s THEN 'white' WHEN s.black_token LIKE %s THEN 'black' END AS ai_color`, with the parameter `AI_TOKEN_PREFIX + "%"`. It goes in the SELECT list, ahead of the `ended` expression, so the parameter tuple becomes `(prefix_like, prefix_like, ttl_seconds, sid)`: positional `%s` order must match text order. G12 catches a swap. It never returns a token.
- The controller `POST /sessions` passes `data.get("opponent")`.

### 2. When and where the AI moves

`sessions_ops.ai_turn(db, socketio, sid)` lives in `sessions_ops.py`. Reason: it reuses `_persist_call_log`, and the existing test seam `sessions_ops.pick_move_with_llm` covers it. It runs in its own transaction, never inside a human's request:

1. `select_state_for_update` (`FOR NO KEY UPDATE`). Return with no effect if: the row is missing, the game is idle, `status != "active"`, `ai_color(row)` is `None`, or it is not the AI's turn on `chess.Board(fen)`.
2. Do what `say_move` does: `rank_moves`, the set of all legal moves, `make_move_normalizer`, `select_last_move` for the prior tone and the last move, and a `CallLog`. The text is `mood = random.choice(AI_MOODS)`.
3. Emit `thinking {on:true, side: ai, status:"thinking"}`, and `retrying` on each retry. Under a `finally`, emit exactly one `on:false`, as `say_move` does.
4. Call `pick_move_with_llm(mood, fen, candidates, prior_tone, last_move, valid_ucis=all_legal, on_retry=..., log=call_log, normalize=...)`. The answer is checked against the full legal set (invariant).
5. **Fallback.** Any exception from step 4 is logged with `logger.exception`, and the AI plays `candidates[0][0]`, the first entry of `rank_moves(board)`. That is Sunfish's best-scored move when the position has more than `ENGINE_TOPN_DEFAULT` (8) legal moves; with 8 or fewer, or if Sunfish raises, it is the first move in python-chess legal order (`engine.py:116-120, 132-133`). Either way it comes from `board.legal_moves` and is checked to be in the legal set before it is pushed. This is the user-approved exception to the legal-move invariant (see Order of work step 6 for its exact wording). The move is stored like a manual move: `tone_summary`, `player_text`, `pre_move_fen` and `prior_tone` all NULL. No call log is persisted. The broadcast has no `text`. Reason: a background turn has no client to return an error to, and a stuck board is worse than a quiet move.
6. Push, `update_after_move`, `insert_move`, commit. On LLM success, persist the call log after the commit, then emit `move` with the same payload as `say_move`: `text` = mood, `tone_summary`, `priorTone`.

Holding the row lock across the LLM call, as `say_move` does, means at most one AI move per AI ply. A second task waits on the lock, then finds it is the human's turn, and makes no LLM call. Nothing else needs this lock during the AI's turn. The human cannot move, and a socket insert takes `FOR KEY SHARE`, which `NO KEY UPDATE` does not block.

**Scheduling.** `_schedule_ai_turn(db, socketio, sid)` calls `socketio.start_background_task(_ai_turn_task, db, socketio, sid)`. This was checked: `flask_socketio/__init__.py:758` hands off to the server's async mode, which is gevent in production and threads in dev. `_ai_turn_task` wraps `ai_turn` and logs any exception. It is triggered from two places:
- **After a human move.** `make_move` and `say_move` call it after their commit and `move` emit, if `ai_color(row)` is set, `new_status == "active"`, and the AI is to move.
- **On a nudge.** A new route `POST /sessions/<sid>/ai-turn {playerToken}` calls `sessions_ops.request_ai_turn(db, socketio, sid, token)`. Its checks run in this order, as in `make_move`: no token → `missing_token` 401; no row → `not_found` 404; idle (`connections_q.is_idle`) → `game_ended` 410; `ai_color(row)` is `None` → `not_ai_game` 409; the token is not the human's → `not_a_player` 403. Both the `ai:` token and this token-authorized route were approved by the user on 2026-12-15. It returns `{"scheduled": bool}`, which is true only when the game is active and the AI is to move. It reads through a new unlocked `queries/sessions.select_state(cur, sid)`, so it never waits behind an AI turn.

**Why a nudge, and when the client sends it.** The opening move, and the recovery after a restart lost a running task, both need the human's socket to be in the room first. Otherwise the broadcast is lost and the board is stuck. So `controller/sockets.py` `on_join_session` returns `True` after `join_room` and `track_join`, and `False` on the idle refusal. python-socketio sends that value as the ack (`socketio/server.py:593-606`). In an AI game, the client emits `join_session` with an ack callback. Inside the ack it re-fetches the session, then calls the nudge. Spam is bounded: a queued task makes no LLM call once the ply is played.

### 3. Mood and display

`AI_MOODS = ("aggressive", "bold", "cautious", "sad", "confident", "playful")` is the six words in `build_move_prompt`'s `MAP` line, so the model knows each one. A new mood is picked for every AI move. The mood is the move's `text`, so the existing `onMove` in `GameView.jsx` shows it as the opponent's chat bubble, plus "Move: …" with the "?" explanation. The existing `thinking` event drives the opponent dots in `Chatbox`. Chatbox does not change.

Frontend:
- `api.js`: `createSession(color, opponent)` sends `{color, opponent: opponent ?? "human"}`. New `requestAiTurn(sessionId, playerToken)`.
- `CreateGameModal.jsx`: two buttons above the colours, "Play a friend" (the default) and "Play the AI". With AI chosen, picking a colour creates the game, stores the token, and navigates straight to `/sessionId/<id>`. No share screen.
- `GameView.jsx`: keep `aiColor` from `getSession`'s `ai_color`, set in the same batch as `color`. The intro text for an AI game is `You're white. Play your first move against the AI.` or `You're black. The AI plays white and moves first.` In an AI game, `onConnect` emits `join_session` with the ack described in 2, on every connect. A two-player game keeps today's `onConnect` exactly. The header adds ` · vs AI`.

### 4. `game_over`

In `make_move` and `say_move`, `ApiError("game_over", 409, status=…)` becomes `game_status=…`. The client never reads that field.

## Invariants this keeps

- **Every move is legal.** The LLM answer is checked against the full legal set. The fallback comes from `board.legal_moves` and is checked again. The invariant's "the request fails" gains one narrow exception, AI turns only, approved by the user on 2026-12-15 (wording in Order of work step 6). A human's `say` still fails when no answer is legal.
- **Secrets and tokens.** The AI token is never returned, logged or broadcast. The GET summary returns `ai_color`, never a token.
- **Failed moves create no `llm_calls` rows.** A fallback writes none.
- **Manual moves keep NULL explanation context.** Fallback moves keep it NULL too.
- **`schema.sql` only adds tables and indexes.** It is untouched.
- **One gunicorn worker.** Background tasks run in that worker, and their emits reach its rooms.
- **The game never reads analysis tables.**
- **Sockets only broadcast state.** The join ack carries no state change. The AI's move starts from HTTP: a human move or the nudge.

New invariant, to be stated in the pull request: at most one AI move per AI ply, and the AI token never leaves the server.

## Gates

The fast tier is `backend/tests/test_single_player_ai.py`. `FakeSocketIO` in `conftest.py` gains `start_background_task(target, *a, **k)`, which records into `.tasks` and does not run it, plus `run_tasks()`. No gate reaches Groq. Gates that use the route patch `app_module.socketio.start_background_task` and `sessions_ops.pick_move_with_llm`.

- **G1** `create_session(db, "white", "ai")`: the INSERT puts the returned token in `white_token`. `black_token` starts with `ai:` and is 35 characters long. The response has `aiColor == "black"`, and none of its values start with `ai:`. 0 tasks. With `"black"`: `aiColor == "white"`.
- **G2** `opponent="robot"` raises `bad_opponent` 400, with 0 INSERTs. `opponent=None` writes `None` for the other column, and `aiColor` is `None`.
- **G3** `make_move` by the human in an AI game (human white, `e2e4`): 1 task is recorded, with target `_ai_turn_task` and args `(db, socketio, "sess0001")`. At return there is 1 `move` emit and 0 LLM calls. A two-player game records 0 tasks. A human move that mates (`status != active`) records 0 tasks.
- **G4** `say_move` in an AI game: 1 task, and 1 LLM call (the human's own). A two-player game: 0 tasks.
- **G5** `ai_turn` at the AI's turn (`AFTER_E4`, AI black): 1 LLM call, with text in `AI_MOODS` and `valid_ucis` of exactly 20 moves. 1 `move` emit with `ply == 2` and `text` equal to the mood. The INSERT has `player_text == mood` and `pre_move_fen == AFTER_E4`. Thinking: the first event is `on:true, side:"black"`, there is exactly 1 `on:false`, and it is last.
- **G6** Fallback, run three ways: the fake raises `URLError`, then `ValueError`, then `RuntimeError`, each after filling the log. Each time: 1 `move` emit, whose `uci == rank_moves(board)[0][0]` and is in the legal set, with no `text`. The moves INSERT has 4 NULL context fields. There are 0 `INSERT INTO llm_call` statements. Thinking is balanced as in G5.
- **G7** The real retry loop. `llm._client` is faked as in `test_llm_call_log.py` and answers `{"uci":"e2e5",...}` every time, with `LLM_BACKOFF_BASE = 0`. The client is called 3 times. The move played is the G6 fallback. `e2e5` is never inserted.
- **G8** `ai_turn` does nothing (0 LLM calls, 0 writes, 0 emits) when the status is `white_won`, when it is the human's turn, in a two-player game, or when the row is missing. Each no-op case is paired, in the same test, with a positive control: the same fake setup with the row changed only to an active AI game at the AI's turn makes 1 LLM call, 1 moves INSERT and 1 `move` emit. A no-op stub fails the control.
- **G9** `request_ai_turn`: at the AI's turn it returns `{"scheduled": True}` with 1 task. At the human's turn: `False` with 0 tasks. A stranger's token: `not_a_player` 403. A two-player game: `not_ai_game` 409. No token: 401. A missing row: `not_found` 404. An idle game (`is_idle` true): `game_ended` 410. In each error case, 0 tasks.
- **G10** `ApiError` from `make_move` and `say_move` on a `white_won` row has code `game_over`, status 409, and payload `game_status == "white_won"`.

The integration tier is `backend/tests/test_single_player_ai_db.py`, with `@pytest.mark.integration`.

- **G11** `POST /sessions {color:"white", opponent:"ai"}`, then `POST /join {playerToken:null}`, returns 409 `session_full`.
- **G12** `GET /sessions/<sid>` on that game returns `ai_color == "black"` and `both_joined is True`, and no string in the body starts with `ai:` or equals the human token. A two-player game returns `ai_color is None`.
- **G13** Two `ai_turn` calls run at once on threads. The first is parked in the LLM fake with a `Latch`, and the second is started while it waits. After both finish: 1 LLM call, 1 `moves` row for the game, and `sessions.fen` is the position after that one move.
- **G14** `SocketIOTestClient.emit("join_session", …, callback=True)` returns `True` for a live game and `False` for an idle one.

The frontend uses vitest.

- **G15** `frontend/src/modules/Menu/CreateGameModal.test.jsx` (new): "Play the AI" then "Black" calls `createSession` once with `("black", "ai")`, navigates to `/sessionId/<id>`, and renders no "Share this URL". "White" alone calls `("white", "human")` and shows the share URL.
- **G16** `GameView.test.jsx`: `FakeSocket.emit` keeps a third-argument ack, and `requestAiTurn` is mocked. In an AI game (`ai_color:"white"`, joined as black), the intro text equals `You're black. The AI plays white and moves first.` Before the ack, `requestAiTurn` has 0 calls. After `ack(true)` it has 1 call, with `(SESSION_ID, "tok-black")`, and `getSession` has 2 calls. A reconnect plus its ack makes 2 nudge calls. In a two-player game, `join_session` gets no ack and there are 0 nudges.

## Assumptions

- A1: A new random mood is picked for each AI move, not one per game. The running `tone_summary` already carries the game's arc.
- A2: When the LLM fails, the AI plays the first move of `rank_moves` instead of stopping. The human sees `Opponent → <san>` with no mood. That is the fallback only. The main path is Groq, as decided. No longer an assumption: the user chose this on 2026-12-15.
- A3: The mood word alone is the AI's chat line and its `MSG`.
- A4: An AI game created with "Random" colour works like any other colour.
- A5: Restart recovery needs a socket reconnect. The socket.io client does that by itself.

## Out of scope (to `BACKLOG.md`)

- AI strength settings, or Sunfish search as the main picker.
- A game-over announcement (already in the backlog).
- The prior tone resets after a fallback move, because its `tone_summary` is NULL. This is the existing "tone continuity" backlog item.
- Rate limiting on `/ai-turn` and `/say`.

## Order of work

1. Gates G1-G16, plus compile-only stubs (`AI_MOODS = ()`, `ai_turn`, `request_ai_turn`, `new_ai_token`, `ai_color`, `requestAiTurn`). Every stub function body raises `NotImplementedError` (JS: `throw new Error("not implemented")`), never returns a no-op value. Show each gate failing, then commit.
2. Helpers and queries.
3. `create_session` and the `game_over` fix.
4. `ai_turn`, scheduling, the nudge route, the socket ack.
5. Frontend: `api.js`, `CreateGameModal`, `GameView`.
6. Docs: `docs/architecture.md` (the HTTP table, the `join_session` ack, the AI turn), `README.md` routes, `BACKLOG.md`, and `docs/project.md`: add the new invariant, and append this sentence, word for word, to the end of the "Every move applied to a board is legal" bullet under Invariants:

   > Exception, AI turns only: in a single-player game, when the LLM call for the AI's move raises or returns no legal answer after its retries, the AI plays the first move of `rank_moves` for the position instead, checked against the same full legal set, and the move keeps NULL explanation context. A human's move request still fails. (Approved by the user, 2026-12-15.)

## Open questions

None left. Two items hit "Stop and ask" and were put to the user on 2026-12-15. Both were approved:
- The fallback move changes the legal-move invariant ("the request fails"). The user chose "Fallback move": a narrow "AI turns only" exception, worded in Order of work step 6.
- The server-held `ai:` token (a new credential kind) and the token-authorized route `POST /sessions/<sid>/ai-turn`. The user said "Yes, go ahead".

No schema change and no dependency. The paid call per AI move was approved earlier.

## Review

1. **High.** Design 2 step 5, Assumption A2, Goal 2. The fallback plays Sunfish's move when the LLM fails or never returns a legal move. `docs/project.md` says that case is retried and then "the request fails". The plan changes an Invariant and a thing the player will notice (the AI silently stops using the LLM), yet "Open questions" says none hit Stop-and-ask. Fix: put this to the user, or word it as a narrow, stated exception for background AI turns only and add that to the project.md invariant text in step 6.
2. **Medium.** Gate G8. The compile-only `ai_turn` stub does nothing, so "0 LLM calls, 0 writes, 0 emits" passes before the work exists. Fix: make the stub raise `NotImplementedError`, and pair each no-op case with a positive control in the same test (the same row at the AI's turn does act).
3. **Medium.** Design 2, `POST /sessions/<sid>/ai-turn`. A new route that authorizes by player token, and a new server-held credential kind (`ai:` token), are auth/permissions work under Stop-and-ask. The plan declares none. Fix: list both in the pull request for the user's confirmation before build, or ask now.
4. **Low.** Design 2 step 5. "Sunfish's top move" is false when the position has 20 or fewer legal moves: `rank_moves` returns python-chess legal order there (`engine.py:119-120`). Fix: say "first of `rank_moves`" and drop "top", or rank the full set.
5. **Low.** Gate G9 covers 401, 403, 409 and the two `scheduled` cases only. `not_found` 404 and `game_ended` 410 from `request_ai_turn` have no gate, and the check order is not stated. Fix: state the order (token, row, idle, ai game, player) and add one gate each for 404 and 410.
6. **Low.** Design 1, `select_session_summary`. The two LIKE parameters are added to the SELECT list, ahead of the existing `ttl_seconds` and `sid` placeholders in the same string. Positional `%s` order must match text order. Fix: say the new params go first in the tuple, and let G12 catch a swap.
7. **Low.** Goal 2 says the game is never stuck. A failure outside the LLM call (DB error at step 6, a crash after the human's move commits) is only logged by `_ai_turn_task` and recovers only on a reconnect (A5). Fix: reword Goal 2 to match, or have the wrapper retry once.

## Decisions

1. **Applied, user-approved 2026-12-15.** The user chose "Fallback move (Recommended)". The exact exception text for `docs/project.md` is in Order of work step 6. Design 2 step 5, Invariants this keeps, A2 and Open questions now cite it.
2. **Applied.** Every stub body now raises `NotImplementedError` (Order of work step 1). G8 pairs each no-op case with a positive control at the AI's turn.
3. **Applied, user-approved 2026-12-15.** The user said "Yes, go ahead" to the `ai:` token and `POST /sessions/<sid>/ai-turn`. Recorded in Design 2 and Open questions.
4. **Applied, with a corrected number.** The claim holds, but the cutoff is `ENGINE_TOPN_DEFAULT = 8` (`engine.py:12`), not 20. Step 5 now says "first entry of `rank_moves`" and spells out both cases, plus the Sunfish-exception path (`engine.py:132-133`). Not ranking the full set: smallest change, and G6 already asserts `rank_moves(board)[0][0]`.
5. **Applied.** The check order is stated (token, row, idle, AI game, player), matching `make_move`. G9 adds `not_found` 404 and `game_ended` 410.
6. **Applied.** Checked `queries/sessions.py:26-34`: `ttl_seconds` and `sid` are the existing params. Design 1 now puts the CASE before `ended` and gives the tuple `(prefix_like, prefix_like, ttl_seconds, sid)`.
7. **Applied as a reword; retry rejected.** Goal 2 now says only an LLM failure is covered by the fallback. Other failures wait for a reconnect or reload, which sends the nudge. A retry in the wrapper would hit the same database error again, and cannot help after a crash.
