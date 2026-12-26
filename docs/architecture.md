# Architecture

Phonetic Chess is a two-player online chess app with one novel input path: instead
of moving a piece, a player types a short phrase describing the *mood* of their
next move ("play it safe", "go for the throat"). The backend ranks legal moves
with a vendored Sunfish static eval, hands the top candidates plus board context
to an LLM, and plays back the move whose character best fits the phrase — along
with a one-sentence rationale the opponent can open.

Both input paths (drag a piece, or type a phrase) write to the same state machine
and broadcast the same `move` event.

---

## Repo layout

```
backend/
  application.py              app wiring: Flask, SocketIO, blueprint
  db.py                       connect(): one short-lived connection per operation
  schema.sql                  baked into the db image at build time
  controller/                 HTTP + WebSocket edges — parse, delegate, serialize
    sessions.py               /sessions REST routes, ApiError -> JSON handler
    sockets.py                join_session / disconnect handlers
  controller_operations/      business logic — takes parsed input, returns payload
    sessions_ops.py           create / get / join / move / say
    engine.py                 Sunfish-backed ranking and static eval
    llm.py                    LLM call (shared Qwen), JSON parsing, retry loop
    presence.py               room membership + idle-session GC
    helpers.py                ids, tokens, PGN append, terminal-status detection
    errors.py                 ApiError
  queries/                    SQL only, one module per table
    sessions.py  moves.py  connections.py  llm_calls.py
  error_logger/logger.py      INFO to stdout, ERROR to error_file/<date>.log
  vendor/sunfish.py           vendored Sunfish 2023 (piece values + PSTs)

frontend/
  nginx.conf                  SPA fallback + /api and /socket.io reverse proxy
  src/
    App.jsx                   two routes: / and /sessionId/:sessionId
    api.js socket.js storage.js
    modules/                  one folder per component, .jsx + .css
      Menu/ GameView/ Chessboard/ Chatbox/ EvalBar/ Avatar/ FatalError/

compose.yaml                  deployed stack: db + migrate + backend + frontend
compose.dev.yaml              dev run override (port 8091, named volume, LLM at 10.0.2.2)
```

The backend's three-layer split is consistent and worth preserving: **controller**
(edge) → **controller_operations** (logic, raises `ApiError`) → **queries** (SQL).
Operations never touch Flask; queries never contain logic.

---

## Runtime topology

```
browser (an SSH tunnel to homeserver)
  │  http://127.0.0.1:8090   (dev run: 8091; the only published port)
  ▼
frontend container — nginx :80
  ├── /            → static Vite bundle, SPA fallback to index.html
  ├── /api/        → proxy_pass http://backend:5001/   (trailing slash strips /api)
  └── /socket.io/  → proxy_pass, Upgrade headers, read timeout 3600s
        │
        ▼
backend container :5001 (expose only, no host port)
  gunicorn -w 1 -k geventwebsocket.gunicorn.workers.GeventWebSocketWorker
        │
        ├──→ db container :5432   postgres:16-alpine, no host port
        └──→ http://llm:8080/v1   shared Qwen (llama.cpp), OpenAI-compatible, via
                                  the openai SDK, over its own internal network
                                  `llm-phonetic-chess`, where the LLM answers as `llm`
                                  (dev run: http://10.0.2.2:8080/v1)

migrate container (one-shot)   psql -1 -f schema.sql against db, on every `up`;
                               the backend starts only after it exits 0
```

`-w 1` is deliberate: Flask-SocketIO has no message queue configured, so
`socketio.emit(..., to=room)` reaches only the clients of the worker that sent it.
Presence now lives in Postgres rather than in per-process dicts, which is a
*prerequisite* for multiple workers, not the thing that achieves it — the message
queue is still missing. The boot wipe (`presence.clear_connections()`,
`application.py:22`) is also single-process by construction: a second worker
starting would clear the first worker's connections.

Locally without Docker, the frontend dev server talks to `http://127.0.0.1:5001`
directly — `api.js:1` and `socket.js:8` default to that when the `VITE_*` build
args are absent.

---

## Data model

Five tables and one reporting view, all declared in `schema.sql`. There is no
user table. Games are kept rather than collected, and the LLM call log is
warehouse data that deliberately outlives a deleted game — see Identity and
session lifecycle.

**sessions** — one row per game.
`id` (8-char base36 PK), `fen`, `pgn`, `white_token`, `black_token`,
`status` CHECK-constrained to `active | white_won | black_won | draw`,
`created_at`, `updated_at`, `last_disconnected_at`. Indexed on `updated_at`.
`last_disconnected_at` is written only by the trigger below and is NULL for a game
no socket has ever left.

**session_connections** — one row per socket per room, `PRIMARY KEY (session_id,
socket_sid)`, cascade-deleted with the session, additionally indexed on
`socket_sid` because the disconnect looks up by socket alone. This is the live
membership of every room. An `AFTER DELETE ... FOR EACH ROW` trigger
(`session_mark_last_disconnect`) stamps `sessions.last_disconnected_at = NOW()`
unconditionally on every row removed.

**moves** — one row per ply, `PRIMARY KEY (session_id, ply)`, cascade-deleted with
the session. Holds `uci`, `san`, and `tone_summary` — the rolling narrative the LLM
maintains. `tone_summary` is NULL for dragged moves. LLM moves also save
`player_text`, `pre_move_fen`, and `prior_tone` in the move transaction.
Nullable `intent` and `rationale` cache the on-demand explanation. Manual and
old moves have NULL context; analysis data is never used to backfill it.
Nullable `ai_line` holds an AI move's chat line (NULL with no line, on a
fallback move, on human rows and on rows from before the column). Nullable
`chat_summary` holds the AI's notes on the chat from the same call (NULL when
it gave none or on a fallback). An insert never names either column when its
value is NULL.

**llm_calls** — one row per committed LLM move, keyed by an
identity `id`. It stores the session and target ply, request context, model and
both retry limits, aggregate outcome and latency, and the parsed success fields.
The outcome is `unexpected` from construction until a terminal `ok`, `exhausted`,
or `transport` result replaces it, so an unanticipated exit cannot make the row
uninsertable and discard earlier attempt history.
`session_id` intentionally has no foreign key: these records are retained as
warehouse data even if a game is deleted. Indexes support session/ply, time, and
outcome filtering. Failed invocations and rolled-back moves create no new rows;
historical failure rows remain. `intent` and `rationale` start NULL and may be
copied after an explanation succeeds. `explain_requests` counts server requests,
including cache hits; `explain_prompt_tokens`, `explain_completion_tokens`, and
`explain_latency_ms` copy successful generation usage and latency. These writes
are best effort. The game and LLM system never read analysis tables.

**llm_call_attempts** — one row per content-loop attempt, keyed by `(call_id,
attempt)` and cascade-deleted with its call. It separates content outcomes
(`bad_json`, `missing_key`, `invalid_uci`, `bad_shape`) from transport failures,
and labels an ending the classifier does not name as `unexpected`. Classified
attempts store the exact response content whenever content was returned;
`unexpected` deliberately stores NULL content and the exception in
`error_detail`. The row also records SDK retry counts, provider HTTP status,
latency, and optional token usage. NULL token counts mean the provider returned
no usage; NULL `sdk_retries` means a transport failure exposed no final count.

**llm_call_metrics** — a daily, per-model view with calls by final outcome,
content-loop attempts, estimated HTTP requests, retry incidence, off-list moves,
latency percentiles, and token totals. Unknown transport retry counts are filled
from that call's recorded SDK retry limit at read time, never stored as measured.

`fen` is the authoritative game state; `pgn` is display-only, appended as text
(`helpers.py:21`) rather than generated by python-chess. Odd `ply` is White.

---

## HTTP API

All JSON. Errors are `{"error": "<code>", ...extra}` with the status carried on the
`ApiError` (`errors.py`), rendered by a single `app_errorhandler` (`sessions.py:10`).

| Route | Does | Notable failures |
|---|---|---|
| `POST /sessions` | Creates a game, assigns the creator a color and token. `opponent: "ai"` gives the other seat to the AI; the response's `aiColor` names it | `bad_color` 400, `bad_opponent` 400, `could_not_allocate_session_id` 500 after 5 id collisions |
| `GET /sessions/<sid>` | Board summary + `evalCp` + `both_joined` + `ended` + `ai_color` | `not_found` 404 |
| `POST /sessions/<sid>/join` | Claims a free color, or re-identifies an existing token; returns `opponentJoined` | `session_full` 409, `game_ended` 410 |
| `POST /sessions/<sid>/move` | Plays an explicit UCI | `game_ended` 410, `not_your_turn` 403, `illegal_move` 400, `game_over` 409, `waiting_for_opponent_join` 409 |
| `POST /sessions/<sid>/say` | Tone phrase → LLM-chosen move | `game_ended` 410, `llm_unavailable` 502, `llm_bad_response` 502, `waiting_for_opponent_join` 409 |
| `POST /sessions/<sid>/ai-turn` | The human's token → schedules the AI's move if it is the AI's turn; returns `{scheduled}` | `missing_token` 401, `not_found` 404, `game_ended` 410, `not_ai_game` 409, `not_a_player` 403 |
| `POST /sessions/<sid>/moves/<ply>/explain` | Either player's token → stored or generated `intent` and `rationale` | `missing_token` 401, `not_a_player` 403, `not_found` 404, `explanation_unavailable` 409, `llm_unavailable` / `llm_bad_response` 502 |

`ended` and `game_ended` are the idle deadline, not `status`: a game won by
checkmate is over in a different sense and is reported through `status`. The read
path reports, every write path refuses — that split is what lets the client show
the final position with a modal over it. `game_ended` is checked ahead of
`game_over` in both move paths, because a game past its deadline is unreachable
however it finished.

## WebSocket events

Room name is `session:<sid>` (`helpers.py:17`).

- **client → server** `join_session {sessionId}` — checks the idle deadline
  first; when the game is past it, the socket joins nothing, is recorded nowhere,
  and gets `game_ended` back. Otherwise it joins the room and inserts its
  `session_connections` row. The check must precede the insert, or the predicate
  sees the joiner and no game is ever idle. Acks `true` when admitted and
  `false` when refused; an AI game's client waits for `true` before nudging the AI.
- **server → client** `game_ended` — `{sessionId}`, to the requesting socket only.
  A silent refusal would leave a reconnecting client in a room receiving no moves
  and given no reason.
- **server → client** `move` — the full post-move payload: `fen`, `pgn`, `status`,
  `ply`, `uci`, `san`, `evalCp`, plus (say-moves and AI LLM moves) `text`,
  `tone_summary`, `priorTone`. An AI move's `text` is its chat line, or its mood when the model gave none. Explanations arrive only through the explanation route.
- **server → client** `thinking` — `{on, side, status}` where status is `thinking`
  or `retrying`, driving the opponent's typing dots and the mover's own subscript.
  Emitted under a `finally`, so the `on:false` always arrives.
- **server → client** `player_joined` — `{color}`, after the claiming transaction
  commits. For the player already waiting; the joiner learns from their own response.

Sockets are broadcast-only for state; every mutation goes over HTTP and comes back
through the room. The client that initiated a move gets it twice (HTTP response and
socket broadcast) and reconciles by comparing FENs (`GameView.jsx:104`).

---

## The move pipeline

### Dragged move — `make_move` (`sessions_ops.py:139`)

Parse UCI → open a transaction and `SELECT ... FOR UPDATE` (`sessions.py:47`) →
status must be `active` → token maps to a color → that color must equal `board.turn`
→ move must be in `board.legal_moves` → compute SAN, push, derive new FEN/PGN/status
→ update session, insert move → commit → emit.

The client is optimistic: it applies the move to a local `chess.js` board first and
calls `game.undo()` if the POST fails (`GameView.jsx:143`).

### Tone move — `say_move` (`sessions_ops.py:213`)

Same lock and ownership checks, then:

1. **Alternation guard** — reads the last move; if the same side made it, reject with
   `waiting_for_opponent_move`. With no prior moves, only White may proceed.
2. **Candidates** — `rank_moves` (`engine.py:110`) converts the FEN into a Sunfish
   `Position`, scores every legal move with `pos.value(move)`, and returns the top 8
   as `(uci, san)` pairs. No search — piece-square deltas and capture bonuses only,
   well under a millisecond. On any Sunfish failure it falls back to the first 8
   legal moves; positions with ≤8 legal moves skip ranking entirely.
3. **Broadcast `thinking`** so the opponent sees dots while the model works.
4. **LLM** — `pick_move_with_llm` (`llm.py:282`) renders its two messages with
   `build_move_prompt` (`llm.py:145`) and hands them to the shared provider loop
   `_pick_move_from_messages` (`llm.py:169`). The user message is one compact JSON
   object with the keys `TONE`, `LAST`, `MSG`, `FEN`, `CAND`, `RULE` — the prior
   tone summary, the opponent's last move as bare UCI, the new phrase, the FEN,
   and the candidate UCIs. Response is forced to `json_object` with
   `{uci, tone_summary}`. Changed 2026-09-19 by
   `plans/machine-readable-move-prompt.md`, which cut the measured input prompt
   from 434.55 to 262.60 tokens; SAN was dropped from the candidate list and an
   absent prior tone is now JSON `null` rather than the prose "(none yet)".
5. **Validation** — the returned UCI is checked against **all legal moves**, not just
   the 8 candidates. The candidate list is advisory by design: the prompt's `RULE`
   key says "choose CAND; leave it only if none fits MSG; tone_summary nonempty,"
   which lets the model play a deliberately off-beat move when the tone calls for
   it while keeping the default sound. Before this check, `make_move_normalizer`
   (`engine.py:15`) turns the written move into one canonical UCI against the
   current board.
6. **Retry and classify** — bad JSON, a missing key, an out-of-set UCI, or a
   response with no usable content retries up to `LLM_MAX_RETRIES` (capped at 3)
   with `LLM_BACKOFF_BASE * 2**attempt` backoff, emitting `status: "retrying"`
   each time. An exception the named classifiers do not recognise is recorded as
   `unexpected`, without raw response content, and follows the same retry path.
   Provider HTTP errors, connection failures, and timeouts are classified as
   `transport` and are not retried by this loop — the SDK already applied its own
   retry policy — so they surface as `llm_unavailable`.
7. **Capture** — an in-memory `CallLog` records the request, every attempt's
   latency, outcome, permitted raw content, token usage, the SDK's retry count
   when available, and the final parsed fields. The SDK and content-loop retry
   counts remain separate.
8. Apply, persist the move with the new `tone_summary` and explanation context,
   and commit its transaction. Only after a successful commit, open a fresh
   connection and atomically write the call and its attempts. A logging failure
   is reported to the error logger but never changes the move result. Then emit
   the move. Indicator cleanup still runs on every move path.

### AI move — `ai_turn` (single player)

An AI game holds a server-side token starting with `ai:` in the AI's seat
(`helpers.new_ai_token`), so both seats are full from creation and join, the move
paths and explain need no AI branch. The token is never returned, logged or
broadcast; `GET /sessions/<sid>` reports only `ai_color`.

After `make_move` or `say_move` commits and broadcasts a human move in a live AI
game, it starts `_ai_turn_task` with `socketio.start_background_task`. The client
also nudges through `POST /sessions/<sid>/ai-turn` after its `join_session` ack,
which plays the AI's opening move when the human is black and recovers a turn a
restart lost. `ai_turn` takes the same `FOR NO KEY UPDATE` row lock as
`say_move` and re-checks it is the AI's turn under it, so at most one AI move is
played per ply. It uses the game's one mood, `ai_mood(sid)`: a word from
`AI_MOODS`, the six words the move prompt knows, chosen by the SHA-256 of the
session id. It is the same on every AI move, after a restart and after a
fallback move, and is never stored on the game. (This replaces A1 of
`plans/single-player-ai.md`, a new mood each move.) It calls `pick_ai_move_with_llm` with it as the message. That
is the same validation and retry loop as a human's phrase, with its own prompt
(`build_ai_move_prompt`): the answer adds a `say` field, a chat message to the
opponent: it answers `HEARD` first and keeps the chat going (a greeting gets a
greeting back and a question); the mood only colors its tone. The prompt's `HEARD` field carries the human's own typed
words from the move just before the AI's ply (`moves.player_text`, read by
`select_last_move`, cut to `AI_HEARD_MAX_CHARS`, 280), so the line answers them
like a conversation ("hi" gets a greeting back). It is null after a drag move,
for the AI's opening move, or if that row is not the human's. It is a JSON
string, data, and does not pick the move: the mood does. The prompt's `CHAT`
field is the AI's memory of the chat: up to `AI_CHAT_MAX_LINES` (5) earlier
lines of the same game, oldest first, as `["you" | "them", text]`, each cut to
`AI_CHAT_LINE_MAX_CHARS` (140). `select_chat_before` reads them from `moves`
only, before `HEARD`'s row: a human row's typed `player_text` and an AI row's
`ai_line`. AI rows with only a mood, and drag moves, take no slot. Older chat
lives in `CHAT_SUMMARY`: the AI's own notes (at most
`AI_CHAT_SUMMARY_MAX_CHARS`, 400), which it rewrites each turn as the answer's
`chat_summary` field and which are stored in `moves.chat_summary`.
`select_latest_chat_summary` reads the latest non-NULL notes of this game's AI
rows before the AI's ply. Missing notes store NULL, never retry, and leave the
previous notes in force for the next turn. `_clean_say` collapses whitespace, strips wrapping quotes
and caps it at `AI_SAY_MAX_CHARS` (140). The line is the move's `text`; with no
usable line, the mood is. A missing line never retries. The line is stored in
`moves.ai_line` (and verbatim in the attempt's `raw_content`), never in
`llm_calls`; `player_text` stays the mood, so "?" explains the mood. A human's `say_move`
keeps `pick_move_with_llm` and its prompt, which has no `say` field. If that
call raises, the AI plays the first move of `rank_moves`, stored like a manual
move (NULL explanation context, no call log). That is the AI-turns-only
exception to the legal-move invariant in `docs/project.md`.

### On-demand explanation

`explain_move` authenticates either player and reads the requested `(session_id,
ply)` from `moves`, without turn or last-mover checks. A cached answer returns
immediately. A cache miss uses that move's saved message, pre-move FEN, prior
tone, UCI and SAN with the LAZY prompt. Generation holds no session row lock.
The answer is saved by updating only `moves.intent` and `moves.rationale`.
Failures use the same LLM error codes as `say_move` and leave the game unchanged.
Concurrent cache misses may generate twice; no shared invocation is guaranteed.

`Chatbox` opens the card with prior tone already present, then shows loading,
the answer, or a card-local error. `GameView` stores the answer on the message;
closing and reopening a cached card makes no request. A failed card can retry.
Each server request attempts an analysis counter update, and successful
generation attempts a separate usage copy. Missing rows or failed analysis
writes have no effect on the answer or cache.

### Tone as game state

`tone_summary` is the interesting piece of design. Each call folds the new message
into a running one-or-two-sentence narrative of the game's mood, stored on the move
row and read back on the next `say` (`moves.py:12`). It gives the model continuity
without replaying the whole message history, so context stays flat-sized regardless
of game length. `intent` and `rationale` are generated on demand per move and feed
the "?" popover in the chat.

### LLM call metrics

The readout is SQL-only. Daily per-model totals keep the content-loop and SDK
transport layers distinct:

```sql
SELECT *
FROM llm_call_metrics
ORDER BY day DESC, model;
```

Break down detectable failure classes directly from attempts:

```sql
SELECT outcome, count(*) AS attempts
FROM llm_call_attempts
GROUP BY outcome
ORDER BY outcome;
```

Provider HTTP failures are queryable without parsing error text:

```sql
SELECT status_code, count(*) AS failures
FROM llm_call_attempts
WHERE outcome = 'transport' AND status_code IS NOT NULL
GROUP BY status_code
ORDER BY status_code;
```

### Evaluation

`evaluate` (`engine.py:89`) sums Sunfish piece-square values, negating when Black is
to move so the result is always centipawns from White's POV. It rides along on every
`move` payload and on `GET /sessions/<sid>`. `EvalBar.jsx` clamps to ±1000cp and
renders the split as two stacked fills. Parse failures return 0 rather than raising.

---

## Identity and session lifecycle

There are no accounts. `POST /sessions` mints an 8-character session id and a
`secrets.token_urlsafe(24)` player token; the token *is* the player's identity and
lives in `sessionStorage` under `pc-token:<sessionId>` (`storage.js`). The second
visitor to `/join` claims whichever color slot is empty; a third gets `session_full`.
Presenting a known token re-identifies the holder, so a refresh keeps your side.

Because the token is per-tab `sessionStorage`, opening the same game in a second tab
claims the *other* color rather than resuming — which is also how you play yourself
during development.

**The idle deadline** (`presence.py`, `queries/connections.py`) — nothing is
collected and no game is ever deleted. A game that goes quiet keeps its row and its
moves, so a player who hits a problem can reach a developer. Whether a game has
*ended* is computed when someone tries to use it, from one expression:

```sql
NOT EXISTS (SELECT 1 FROM session_connections c WHERE c.session_id = s.id)
AND COALESCE(s.last_disconnected_at, s.created_at) < NOW() - make_interval(secs => %s)
```

Nobody connected right now, and the room empty longer than `IDLE_TTL_SECONDS`
(default 600). `COALESCE` covers the game created and never opened, which has no
stamp and is judged from `created_at`.

`presence.py` holds no state and starts nothing — no lock, no dicts, no timers, no
boot-time rebuild — so two callers for unrelated games never contend, and a restart
loses nothing it has to reconstruct. A socket join inserts a row; a disconnect
deletes every row for that socket and the trigger stamps each affected game.

The stamp is written on **every** disconnect, not only the last one. Guarding on
"was this the last row?" loses the write when two sockets of one game disconnect in
concurrent transactions — neither sees the other's uncommitted delete under READ
COMMITTED — and a NULL stamp then falls through to `created_at`, reporting a
half-hour game as ended seconds after both its tabs close. Written
unconditionally, a NULL stamp means exactly one thing: no socket has ever left.

A disconnect from a game with a phrase in flight waits for the LLM call, because
the trigger's `UPDATE sessions` needs the row `say_move` holds. Leave it: the call
is bounded by `LLM_TIMEOUT`, and the only effect is that the clock starts late,
which keeps the game joinable slightly longer. A `lock_timeout` here would trade a
late write for a lost one, and a lost stamp reads as a game never opened.

On boot, `presence.clear_connections()` (`application.py:22`) deletes every
connection row — sockets do not outlive the process that held them, so rows
orphaned by a crash go with them. The restart grace falls out of the trigger rather
than being coded: the DELETE fires it once per row, so every game that had
connections gets a fresh full window from boot, while a game that had none keeps
its stamp and stays correctly ended.

There is no heartbeat of ours. Socket.IO already pings each client every
`ping_interval` (25s) and reaps anything missing a pong within `ping_timeout`
(20s), firing the same `disconnect` handler a clean close does.

`say_move` and `make_move` take `FOR NO KEY UPDATE`, not `FOR UPDATE`
(`queries/sessions.py:61`). A `session_connections` insert makes Postgres check the
foreign key by taking `FOR KEY SHARE` on the parent row, which `FOR UPDATE` blocks
— so a socket joining a game with a phrase in flight would wait up to ~90s.
`FOR NO KEY UPDATE` still conflicts with itself, so mover-versus-mover exclusion is
unchanged.

There is no `abandoned` status: ended-ness is computed, never stored, and no game is
deleted either. The value was carried in the CHECK constraint as a dead option for a
while and removed on 2026-09-13, once nothing had ever written it. `schema.sql`
narrows the constraint with an explicit drop-and-add, because
`CREATE TABLE IF NOT EXISTS` cannot alter a table that already exists.

---

## Frontend

React 19 + Vite, two routes (`App.jsx`): `/` renders the menu, `/sessionId/:sessionId`
renders the game. Anything else redirects to `/`.

`GameView.jsx` is the only stateful component. It owns a single long-lived `chess.js`
instance (created once via lazy `useState`) as the local mirror of server state, plus
`position`, `messages`, `evalCp`, `thinkingSide`, and selection state. Two effects:
one loads and joins the session, one manages the socket subscription — keyed on
`color` so it connects only after identity is known, and disconnecting on cleanup.

`ChessBoard` and `EvalBar` are presentational. `Chatbox` renders the message log,
the per-move "?" explanation card, thinking dots for either side, and the input,
disabled whenever it isn't your turn or a move is being computed.

A game past its deadline gets its own render branch rather than a flag on the main
one: that render gates the board on `color`, which stays null here so the socket
effect returns early and no socket is opened. The branch renders the final position
with `GameEndedModal` over it, orientation fixed white — colour is not recoverable
client-side, since storage keeps only the token and the one call that maps a token
to a colour is the join that now refuses. The board is behind the modal, so the
orientation is cosmetic. A `game_ended` socket listener sets the same flag, for a
client that joined before the deadline and reconnects after it.

Two LLM errors are handled specially on send (`GameView.jsx:158`): `llm_bad_response`
and `llm_unavailable` both remove the optimistic bubble, restore the text to the
draft box so the phrase isn't lost, and show an inline subscript error rather than a
chat message.

---

## Configuration

The LLM settings are read once at import (`llm.py`), so the backend must restart
to pick up a change. `LLM_BASE_URL` points at any OpenAI-compatible server
(compose sets it: `http://llm:8080/v1` for the deployed stack,
`http://10.0.2.2:8080/v1` for a dev run; default `http://127.0.0.1:8080/v1`).
`LLM_API_KEY` is this app's own key: the shared server checks a key per app, and
`compose.yaml` refuses to start without it (`${LLM_API_KEY:?}`). Outside Docker
it defaults to a placeholder, only so the SDK starts. `DATABASE_URL` is read per
connection by `db.py`; `compose.yaml` builds it from `DB_PASSWORD`, so the value
in `backend/.env` is ignored under Docker. The stack's `.env` reaches the backend
through `env_file`.

Optional: `LLM_MODEL` (default `qwen4-35b-a3b`), `LLM_TIMEOUT`
(30), `LLM_REASONING_EFFORT` (`off` — sent on every call as
`extra_body={"reasoning_effort": ...}`, because this server's chat template
thinks at `high` when it is unset, and every move is one latency-sensitive call;
`low`, `high`, `xhigh` turn thinking on. `llm_calls.reasoning_effort` records it;
rows from before the move to Qwen say `none`, and are not backfilled. The server
answers HTTP 500 to the old provider's `reasoning_format` field, so it is not
sent), `LLM_MAX_TOKENS` (400 — declared on every call, so a runaway reply cannot
hold a slot of the shared server; a value that truncates the reply yields invalid
JSON), `LLM_MAX_RETRIES` (3, hard-capped at 3),
`LLM_BACKOFF_BASE` (0.5),
`IDLE_TTL_SECONDS` (600 — how long a room must sit empty before the game is
refused; it is compared against, not counted down, and nothing is deleted when it
passes).

Frontend config is build-time only — Vite inlines `VITE_API_BASE` and
`VITE_SOCKET_URL` into the bundle, passed as Docker build args, so changing them
requires a rebuild rather than a restart.

---

## Deployment

The stack runs on homeserver as a client stack, run by root through
`sudo deploy-app` from `/srv/stacks/phonetic-chess` (root-owned, mode 700;
`compose.yaml`, from the server's client template). Only the frontend publishes
a port, on `127.0.0.1:8090`; people reach it through an SSH tunnel.
Database data lives under `/data/clients/phonetic-chess/pg`, which the server
backs up nightly (the db carries the `backup.postgres` labels).

Deploys are pulled: homeserver's `deploy-watch` checks `main` once a minute and,
when every CI check on a new commit is green, runs `deploy-app phonetic-chess <sha>`,
which checks out that commit and runs `docker compose up -d --build --remove-orphans`.
Before the backend starts, the one-shot `migrate` service applies `schema.sql`
in one transaction, so a schema change reaches the database on every deploy. `db`
uses the plain postgres image, so a schema edit rebuilds only `migrate` and never
recreates the database container. The frontend restarts whenever the backend is
recreated (`depends_on ... restart: true`), because nginx resolves the backend's
address once, at start.

The backend is the only service on the external network `llm-phonetic-chess`,
which it needs to reach the LLM. The server makes that network internal and for
this app alone, with the LLM container on it as `llm`; it sends this app's
`LLM_API_KEY` on every call. Besides its own stack, only the LLM container can
reach `backend:5001`; the API has no auth (see CORS below).

A dev run (`compose.dev.yaml` on top) is the same stack for user `dev`: port
8091, a named volume, the LLM at `http://10.0.2.2:8080/v1`, no external
network, and dev's own LLM key in the repo-root `.env`.

---

## Structural notes

Recorded as observations, not proposed work.

**One connection per operation.** `db.connect()` is a context manager opening a
short-lived `psycopg.connect(...)`; `application.py` passes the *factory* to the
blueprint and to presence, and each operation opens and closes its own. This is
deliberate rather than incidental. Transaction state lives on the connection:
`Transaction._push_savepoint` decides outer-vs-inner by checking
`pgconn.transaction_status == IDLE`, so a second `transaction()` entered on a shared
connection while the first is open becomes a **SAVEPOINT inside it** — one game's
ROLLBACK then discards another's committed move. psycopg's connection lock
(`connection.py:77`) does not prevent it: it is taken per operation and is not held
across a `with pg.transaction()` block. A pool would work too; at this traffic level
a connect costs ~1-3 ms against a call that may take 30 s.

**The LLM call sits inside the transaction.** `say_move` holds the `FOR UPDATE` row
lock across the entire LLM round-trip — up to `LLM_TIMEOUT` seconds plus retries and
backoff. Nothing waits on it: no move is accepted until both colours are claimed, and
`join_session` answers a returning player and a full game from an unlocked lookup, so
the lock is only ever taken while a colour is still free. What remains is a resource
argument — each in-flight `say_move` pins one Postgres backend.

**The alternation guard is redundant.** `say_move`'s last-mover check duplicates the
`my_color != board.turn` check that follows it, since both derive from the same move
sequence. Harmless defense in depth, but it is the reason `say` needs a `moves` read
that `move` doesn't.

**The test suite is two tiers.** `backend/tests/` runs against fakes by default;
`@pytest.mark.integration` marks the tests that need a live Postgres, which
`backend/scripts/testdb.sh` brings up on 127.0.0.1:55432 (in CI, on a port
Docker picks: `TESTDB_PORT=auto`). The frontend uses vitest
against a hand-driven fake socket. See `docs/project.md` for the commands.

**CORS is fully open** — `CORS(app)` and `cors_allowed_origins="*"` (`application.py:21`).
Behind the nginx same-origin setup nothing depends on it, but it means the API
is callable from any origin. Combined with the absence of rate limiting, session
creation and LLM calls are unmetered per client; the README names Flask-Limiter as
the intended next hardening step.
