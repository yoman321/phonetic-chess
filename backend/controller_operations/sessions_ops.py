"""Business logic for the /sessions HTTP routes.

Each function takes already-parsed inputs and returns the success
payload. On any failure it raises ApiError; the controller's error
handler turns that into the HTTP response.
"""
import hashlib
import json
import random
import time
import urllib.error

import chess
import psycopg

from controller_operations.engine import evaluate, make_move_normalizer, rank_moves
from controller_operations.errors import ApiError
from controller_operations.helpers import (
    AI_TOKEN_PREFIX,
    START_FEN,
    ai_color,
    append_pgn,
    new_ai_token,
    new_player_token,
    new_session_id,
    room_name,
    status_from_board,
)
from controller_operations.llm import (
    AI_CHAT_MAX_LINES,
    CallLog,
    explain_move_with_llm,
    pick_ai_move_with_llm,
    pick_move_with_llm,
)
from controller_operations.presence import IDLE_TTL_SECONDS
from error_logger import logger
from queries import connections as connections_q
from queries import llm_calls as llm_calls_q
from queries import moves as moves_q
from queries import sessions as sessions_q


def _persist_call_log(db, call_log):
    """Write one complete log atomically, without affecting the move path."""
    if call_log is None or not call_log.attempt_rows:
        return
    try:
        with db() as pg, pg.transaction(), pg.cursor() as cur:
            call_id = llm_calls_q.insert_call(cur, call_log.call_record())
            llm_calls_q.insert_attempts(cur, call_id, call_log.attempt_rows)
    except Exception:
        logger.exception(
            "persist_call_log: could_not_persist_llm_call sid=%s", call_log.session_id
        )


def create_session(db, requested_color, opponent=None):
    if requested_color in (None, "random"):
        color = random.choice(("white", "black"))
    elif requested_color in ("white", "black"):
        color = requested_color
    else:
        logger.error("create_session: bad_color requested=%r", requested_color)
        raise ApiError("bad_color", 400)

    if opponent in (None, "human"):
        other_token, ai_side = None, None
    elif opponent == "ai":
        # Both seats are full from the start, so join, the move paths and
        # explain need no AI branch: nobody else can claim the AI's seat.
        other_token = new_ai_token()
        ai_side = "black" if color == "white" else "white"
    else:
        logger.error("create_session: bad_opponent requested=%r", opponent)
        raise ApiError("bad_opponent", 400)

    token = new_player_token()

    with db() as pg, pg.cursor() as cur:
        for _ in range(5):
            sid = new_session_id()
            try:
                row = sessions_q.insert_session(
                    cur, sid, START_FEN, color, token, other_token
                )
            except psycopg.errors.UniqueViolation:
                continue
            # Nothing is scheduled: created_at defaults to NOW(), so a game
            # nobody opens passes its deadline on that alone.
            # No AI move here: the human is not in the room yet, so its
            # broadcast would be lost. The client nudges once it has joined.
            return {**row, "color": color, "playerToken": token,
                    "aiColor": ai_side}
    logger.error("create_session: could_not_allocate_session_id after 5 attempts")
    raise ApiError("could_not_allocate_session_id", 500)


def get_session(db, sid):
    with db() as pg, pg.cursor() as cur:
        row = sessions_q.select_session_summary(
            cur, sid, IDLE_TTL_SECONDS, AI_TOKEN_PREFIX + "%"
        )
    if not row:
        logger.error("get_session: not_found sid=%s", sid)
        raise ApiError("not_found", 404)
    row["evalCp"] = evaluate(chess.Board(row["fen"]))
    return row


def join_session(db, socketio, sid, existing_token):
    # Returning player, or a full game. Pure lookup, no lock: this is the path
    # that would otherwise wait on an in-flight say_move holding the row.
    with db() as pg, pg.cursor() as cur:
        row = sessions_q.select_tokens(cur, sid)
        if not row:
            logger.error("join_session: not_found sid=%s", sid)
            raise ApiError("not_found", 404)

        # Before the returning-player branch: a returning player and a new
        # joiner are refused alike once the deadline has passed.
        if connections_q.is_idle(cur, sid, IDLE_TTL_SECONDS):
            logger.error("join_session: game_ended sid=%s", sid)
            raise ApiError("game_ended", 410)

        # The guard matters: a None token compares equal to a NULL column and
        # would hand a joiner a colour they never claimed.
        if existing_token:
            if existing_token == row["white_token"]:
                return {"color": "white", "playerToken": existing_token,
                        "opponentJoined": bool(row["black_token"])}
            if existing_token == row["black_token"]:
                return {"color": "black", "playerToken": existing_token,
                        "opponentJoined": bool(row["white_token"])}

        if row["white_token"] and row["black_token"]:
            # A third visitor, or a player whose sessionStorage was cleared.
            logger.error("join_session: session_full sid=%s", sid)
            raise ApiError("session_full", 409)

    # A colour is free, so by invariant 8 no move has been accepted and nothing
    # can be holding this row. Claim it under the lock.
    with db() as pg, pg.transaction(), pg.cursor() as cur:
        row = sessions_q.select_tokens_for_update(cur, sid)
        if not row:
            logger.error("join_session: not_found sid=%s", sid)
            raise ApiError("not_found", 404)

        token = new_player_token()
        if not row["white_token"]:
            sessions_q.set_white_token(cur, sid, token)
            color, opponent_joined = "white", bool(row["black_token"])
        elif not row["black_token"]:
            sessions_q.set_black_token(cur, sid, token)
            color, opponent_joined = "black", bool(row["white_token"])
        else:
            # Lost a race for the last slot between the lookup and the lock.
            logger.error("join_session: session_full sid=%s", sid)
            raise ApiError("session_full", 409)

    # After commit, matching make_move and say_move: emitting before it would
    # enable the waiting player's input for a claim a failed commit never made.
    socketio.emit("player_joined", {"color": color}, to=room_name(sid))
    return {"color": color, "playerToken": token,
            "opponentJoined": opponent_joined}


def make_move(db, socketio, sid, uci, token):
    if not uci:
        logger.error("make_move: missing_uci sid=%s", sid)
        raise ApiError("missing_uci", 400)
    if not token:
        logger.error("make_move: missing_token sid=%s", sid)
        raise ApiError("missing_token", 401)

    try:
        move = chess.Move.from_uci(uci)
    except Exception:
        logger.exception("make_move: bad_uci sid=%s uci=%r", sid, uci)
        raise ApiError("bad_uci", 400)

    with db() as pg, pg.transaction(), pg.cursor() as cur:
        row = sessions_q.select_state_for_update(cur, sid)
        if not row:
            logger.error("make_move: not_found sid=%s", sid)
            raise ApiError("not_found", 404)
        # Ahead of game_over: a game past its deadline is unreachable however it
        # finished, so the deadline is the more useful answer. Evaluated under
        # the row lock, so it is consistent with the state validated below.
        if connections_q.is_idle(cur, sid, IDLE_TTL_SECONDS):
            logger.error("make_move: game_ended sid=%s", sid)
            raise ApiError("game_ended", 410)
        if row["status"] != "active":
            logger.error("make_move: game_over sid=%s status=%s", sid, row["status"])
            raise ApiError("game_over", 409, game_status=row["status"])
        if not row["white_token"] or not row["black_token"]:
            logger.info("make_move: waiting_for_opponent_join sid=%s", sid)
            raise ApiError("waiting_for_opponent_join", 409)

        if token == row["white_token"]:
            my_color = chess.WHITE
        elif token == row["black_token"]:
            my_color = chess.BLACK
        else:
            logger.error("make_move: not_a_player sid=%s", sid)
            raise ApiError("not_a_player", 403)

        board = chess.Board(row["fen"])
        if my_color != board.turn:
            logger.error("make_move: not_your_turn sid=%s", sid)
            raise ApiError("not_your_turn", 403)
        if move not in board.legal_moves:
            logger.error(
                "make_move: illegal_move sid=%s uci=%s fen=%s",
                sid, uci, row["fen"],
            )
            raise ApiError("illegal_move", 400, fen=row["fen"])

        san = board.san(move)
        board.push(move)
        ply = board.ply()
        new_fen = board.fen()
        new_pgn = append_pgn(row["pgn"], ply, san)
        new_status = status_from_board(board)

        sessions_q.update_after_move(cur, sid, new_fen, new_pgn, new_status)
        moves_q.insert_move(cur, sid, ply, uci, san)

    payload = {
        "fen": new_fen,
        "pgn": new_pgn,
        "status": new_status,
        "ply": ply,
        "uci": uci,
        "san": san,
        "evalCp": evaluate(board),
    }
    socketio.emit("move", payload, to=room_name(sid))
    if _ai_to_move(row, board, new_status):
        _schedule_ai_turn(db, socketio, sid)
    return payload


def say_move(db, socketio, sid, text, token):
    if not text:
        logger.error("say_move: missing_text sid=%s", sid)
        raise ApiError("missing_text", 400)
    if not token:
        logger.error("say_move: missing_token sid=%s", sid)
        raise ApiError("missing_token", 401)

    with db() as pg, pg.transaction(), pg.cursor() as cur:
        row = sessions_q.select_state_for_update(cur, sid)
        if not row:
            logger.error("say_move: not_found sid=%s", sid)
            raise ApiError("not_found", 404)
        # Ahead of game_over: a game past its deadline is unreachable however it
        # finished, so the deadline is the more useful answer. Evaluated under
        # the row lock, so it is consistent with the state validated below.
        if connections_q.is_idle(cur, sid, IDLE_TTL_SECONDS):
            logger.error("say_move: game_ended sid=%s", sid)
            raise ApiError("game_ended", 410)
        if row["status"] != "active":
            logger.error(
                "say_move: game_over sid=%s status=%s", sid, row["status"]
            )
            raise ApiError("game_over", 409, game_status=row["status"])
        if not row["white_token"] or not row["black_token"]:
            logger.info("say_move: waiting_for_opponent_join sid=%s", sid)
            raise ApiError("waiting_for_opponent_join", 409)

        if token == row["white_token"]:
            my_color = chess.WHITE
        elif token == row["black_token"]:
            my_color = chess.BLACK
        else:
            logger.error("say_move: not_a_player sid=%s", sid)
            raise ApiError("not_a_player", 403)

        prior_row = moves_q.select_last_move(cur, sid)

        if prior_row is None:
            # Game just started — only white can make the first move.
            if my_color != chess.WHITE:
                logger.error(
                    "say_move: waiting_for_opponent_move sid=%s (no prior moves)",
                    sid,
                )
                raise ApiError("waiting_for_opponent_move", 409)
        else:
            last_mover = (
                chess.WHITE if prior_row["ply"] % 2 == 1 else chess.BLACK
            )
            if last_mover == my_color:
                logger.error("say_move: waiting_for_opponent_move sid=%s", sid)
                raise ApiError("waiting_for_opponent_move", 409)

        board = chess.Board(row["fen"])
        if my_color != board.turn:
            logger.error("say_move: not_your_turn sid=%s", sid)
            raise ApiError("not_your_turn", 403)

        candidates = rank_moves(board)
        if not candidates:
            logger.error(
                "say_move: no_legal_moves sid=%s fen=%s", sid, row["fen"]
            )
            raise ApiError("no_legal_moves", 409)
        all_legal_ucis = {m.uci() for m in board.legal_moves}
        normalize_move = make_move_normalizer(board)

        if prior_row:
            last_move = (prior_row["uci"], prior_row["san"])
            prior_tone = prior_row["tone_summary"] or ""
        else:
            last_move = None
            prior_tone = ""

        player_side = "white" if my_color == chess.WHITE else "black"
        socketio.emit(
            "thinking",
            {"on": True, "side": player_side, "status": "thinking"},
            to=room_name(sid),
        )

        # Everything from here to the end of the transaction runs under a
        # finally, so no exception type — mapped, unmapped, or raised by the
        # write — can leave the mover's indicator spinning and their input
        # disabled. Do not restore the per-except emits: two `on:false` on the
        # mapped paths breaks the same invariant from the other side.
        try:
            def _on_llm_retry(attempt):
                socketio.emit(
                    "thinking",
                    {
                        "on": True,
                        "side": player_side,
                        "status": "retrying",
                        "attempt": attempt,
                    },
                    to=room_name(sid),
                )

            call_log = CallLog(
                sid, board.ply() + 1, row["fen"], text, candidates, prior_tone
            )
            try:
                chosen_uci, tone_summary = pick_move_with_llm(
                    text, row["fen"], candidates, prior_tone, last_move,
                    valid_ucis=all_legal_ucis,
                    on_retry=_on_llm_retry,
                    log=call_log,
                    normalize=normalize_move,
                )
            except (urllib.error.URLError, TimeoutError) as e:
                logger.exception("say_move: llm_unavailable sid=%s", sid)
                raise ApiError("llm_unavailable", 502, detail=str(e))
            except (ValueError, json.JSONDecodeError, KeyError) as e:
                logger.exception("say_move: llm_bad_response sid=%s", sid)
                raise ApiError("llm_bad_response", 502, detail=str(e))

            move = chess.Move.from_uci(chosen_uci)
            san = board.san(move)
            board.push(move)
            ply = board.ply()
            new_fen = board.fen()
            new_pgn = append_pgn(row["pgn"], ply, san)
            new_status = status_from_board(board)

            sessions_q.update_after_move(cur, sid, new_fen, new_pgn, new_status)
            moves_q.insert_move(
                cur, sid, ply, chosen_uci, san, tone_summary or None,
                player_text=text, pre_move_fen=row["fen"], prior_tone=prior_tone,
            )
        finally:
            # On success this fires inside the transaction, before the `move`
            # event at the end. Harmless: the client clears thinkingSide on both.
            socketio.emit(
                "thinking", {"on": False, "side": player_side},
                to=room_name(sid),
            )
    # Only a committed move is eligible for best-effort analysis logging.
    _persist_call_log(db, call_log)

    payload = {
        "fen": new_fen,
        "pgn": new_pgn,
        "status": new_status,
        "ply": ply,
        "uci": chosen_uci,
        "san": san,
        "text": text,
        "tone_summary": tone_summary,
        "priorTone": prior_tone or "",
        "evalCp": evaluate(board),
    }
    socketio.emit("move", payload, to=room_name(sid))
    if _ai_to_move(row, board, new_status):
        _schedule_ai_turn(db, socketio, sid)
    return payload


# The six words in build_move_prompt's MAP line, so the model knows each one.
AI_MOODS = ("aggressive", "bold", "cautious", "sad", "confident", "playful")


def ai_mood(sid):
    """The AI's one mood for this game, so it reads as one person in chat.

    From the session id: nothing to store, and the same after a restart or a
    fallback move. SHA-256, not hash(), which is salted per process.
    """
    digest = hashlib.sha256(sid.encode("utf-8")).hexdigest()
    return AI_MOODS[int(digest, 16) % len(AI_MOODS)]


def _ai_to_move(row, board, status):
    side = ai_color(row)
    return (
        side is not None
        and status == "active"
        and board.turn == (chess.WHITE if side == "white" else chess.BLACK)
    )


def _schedule_ai_turn(db, socketio, sid):
    # After the caller's commit and broadcast, never inside its request: the
    # AI's LLM call must not hold the human's request open.
    socketio.start_background_task(_ai_turn_task, db, socketio, sid)


def _ai_turn_task(db, socketio, sid):
    # A background task has no caller to raise to. A turn lost here is
    # scheduled again by the next nudge (a reconnect or a reload).
    try:
        ai_turn(db, socketio, sid)
    except Exception:
        logger.exception("ai_turn: failed sid=%s", sid)


def _ai_chat(rows, side):
    """Turn chat rows (newest first) into ("you" | "them", text), oldest first."""
    chat = []
    for r in reversed(rows):
        # A human row gives its typed text. An AI row gives only its line:
        # its player_text is the mood, not speech.
        ai_row = (r["ply"] % 2 == 1) == (side == "white")
        text = r["ai_line"] if ai_row else r["player_text"]
        if text:
            chat.append(("you" if ai_row else "them", text))
    return chat


def ai_turn(db, socketio, sid):
    """Play the AI's move if, under the row lock, it is the AI's turn.

    The lock is held across the LLM call, as in say_move, so a second task for
    the same ply waits, then finds it is the human's turn and does nothing.
    """
    call_log = None
    with db() as pg, pg.transaction(), pg.cursor() as cur:
        row = sessions_q.select_state_for_update(cur, sid)
        if not row or connections_q.is_idle(cur, sid, IDLE_TTL_SECONDS):
            return
        board = chess.Board(row["fen"])
        if not _ai_to_move(row, board, row["status"]):
            return
        candidates = rank_moves(board)
        if not candidates:
            return
        all_legal_ucis = {m.uci() for m in board.legal_moves}

        side = ai_color(row)
        prior_row = moves_q.select_last_move(cur, sid)
        if prior_row:
            last_move = (prior_row["uci"], prior_row["san"])
            prior_tone = prior_row["tone_summary"] or ""
            # Only the human's own typed words: an AI row holds a mood, and
            # odd plies are white's. A drag move stores NULL.
            humans_row = (prior_row["ply"] % 2 == 1) == (side == "black")
            heard = prior_row["player_text"] if humans_row else None
            # The chat before HEARD's row. AI black: the human plays odd plies.
            chat = _ai_chat(
                moves_q.select_chat_before(
                    cur, sid, prior_row["ply"], 1 if side == "black" else 0,
                    AI_CHAT_MAX_LINES,
                ),
                side,
            )
            # The AI's latest notes, from its own rows (AI black: even plies)
            # before its ply. They cover what the chat window no longer shows.
            summary_row = moves_q.select_latest_chat_summary(
                cur, sid, prior_row["ply"] + 1, 0 if side == "black" else 1,
            )
            prior_chat_summary = summary_row["chat_summary"] if summary_row else None
        else:
            last_move = None
            prior_tone = ""
            heard = None
            chat = []
            prior_chat_summary = None

        mood = ai_mood(sid)
        socketio.emit(
            "thinking", {"on": True, "side": side, "status": "thinking"},
            to=room_name(sid),
        )
        # Under a finally, as in say_move: exactly one `on:false`, whatever raises.
        try:
            def _on_llm_retry(attempt):
                socketio.emit(
                    "thinking",
                    {"on": True, "side": side, "status": "retrying",
                     "attempt": attempt},
                    to=room_name(sid),
                )

            call_log = CallLog(
                sid, board.ply() + 1, row["fen"], mood, candidates, prior_tone
            )
            try:
                chosen_uci, tone_summary, say, chat_summary = pick_ai_move_with_llm(
                    mood, row["fen"], candidates, prior_tone, last_move,
                    heard=heard,
                    chat=chat,
                    prior_chat_summary=prior_chat_summary,
                    valid_ucis=all_legal_ucis,
                    on_retry=_on_llm_retry,
                    log=call_log,
                    normalize=make_move_normalizer(board),
                )
            except Exception:
                # The AI-turns-only exception to the legal-move invariant
                # (docs/project.md): no client waits on this turn, so a stuck
                # board is worse than a quiet engine move. It keeps NULL
                # explanation context and writes no call log.
                logger.exception("ai_turn: llm_failed_fallback sid=%s", sid)
                chosen_uci, tone_summary, mood, call_log, say, chat_summary = (
                    candidates[0][0], None, None, None, None, None
                )
            if chosen_uci not in all_legal_ucis:
                raise ValueError(f"ai_turn: not a legal move {chosen_uci!r}")

            move = chess.Move.from_uci(chosen_uci)
            san = board.san(move)
            board.push(move)
            ply = board.ply()
            new_fen = board.fen()
            new_pgn = append_pgn(row["pgn"], ply, san)
            new_status = status_from_board(board)

            sessions_q.update_after_move(cur, sid, new_fen, new_pgn, new_status)
            if mood is None:
                moves_q.insert_move(cur, sid, ply, chosen_uci, san)
            else:
                moves_q.insert_move(
                    cur, sid, ply, chosen_uci, san, tone_summary or None,
                    player_text=mood, pre_move_fen=row["fen"],
                    prior_tone=prior_tone, ai_line=say,
                    chat_summary=chat_summary,
                )
        finally:
            socketio.emit(
                "thinking", {"on": False, "side": side}, to=room_name(sid),
            )
    _persist_call_log(db, call_log)

    payload = {
        "fen": new_fen,
        "pgn": new_pgn,
        "status": new_status,
        "ply": ply,
        "uci": chosen_uci,
        "san": san,
        "evalCp": evaluate(board),
    }
    if mood is not None:
        # The chat line is a side output; with none, the mood is still true
        # data about this move. player_text above stays the mood: it is what
        # picked the move, so the "?" card explains it.
        payload.update(
            {"text": say or mood, "tone_summary": tone_summary,
             "priorTone": prior_tone or ""}
        )
    socketio.emit("move", payload, to=room_name(sid))


def request_ai_turn(db, socketio, sid, token):
    """The human asks the AI to move: the opening move when the human is
    black, or a turn a restart lost. Unlocked, so it never waits behind an
    AI turn in flight; the turn itself re-checks under the lock."""
    if not token:
        logger.error("request_ai_turn: missing_token sid=%s", sid)
        raise ApiError("missing_token", 401)
    with db() as pg, pg.cursor() as cur:
        row = sessions_q.select_state(cur, sid)
        if not row:
            logger.error("request_ai_turn: not_found sid=%s", sid)
            raise ApiError("not_found", 404)
        if connections_q.is_idle(cur, sid, IDLE_TTL_SECONDS):
            logger.error("request_ai_turn: game_ended sid=%s", sid)
            raise ApiError("game_ended", 410)
    side = ai_color(row)
    if side is None:
        logger.error("request_ai_turn: not_ai_game sid=%s", sid)
        raise ApiError("not_ai_game", 409)
    human_token = row["black_token"] if side == "white" else row["white_token"]
    if token != human_token:
        logger.error("request_ai_turn: not_a_player sid=%s", sid)
        raise ApiError("not_a_player", 403)

    scheduled = _ai_to_move(row, chess.Board(row["fen"]), row["status"])
    if scheduled:
        _schedule_ai_turn(db, socketio, sid)
    return {"scheduled": scheduled}


def explain_move(db, sid, ply, player_token):
    # Analysis writes are isolated from authentication, generation and caching.
    try:
        with db() as pg, pg.transaction(), pg.cursor() as cur:
            llm_calls_q.increment_explain_requests(cur, sid, ply)
    except Exception:
        logger.exception("explain_move: could_not_count_request sid=%s", sid)

    if not player_token:
        raise ApiError("missing_token", 401)
    with db() as pg, pg.cursor() as cur:
        session = sessions_q.select_tokens(cur, sid)
        if not session:
            raise ApiError("not_found", 404)
        if player_token not in (session["white_token"], session["black_token"]):
            raise ApiError("not_a_player", 403)
        move = moves_q.get_for_explain(cur, sid, ply)
    if not move:
        raise ApiError("not_found", 404)
    if move["intent"] is not None and move["rationale"] is not None:
        return {"intent": move["intent"], "rationale": move["rationale"]}
    if move["player_text"] is None or move["pre_move_fen"] is None:
        raise ApiError("explanation_unavailable", 409)

    started_at = time.monotonic()
    try:
        intent, rationale, usage = explain_move_with_llm(
            move["player_text"], move["pre_move_fen"], move["prior_tone"],
            move["uci"], move["san"],
        )
    except (urllib.error.URLError, TimeoutError) as e:
        raise ApiError("llm_unavailable", 502, detail=str(e)) from e
    except (ValueError, json.JSONDecodeError, KeyError) as e:
        raise ApiError("llm_bad_response", 502, detail=str(e)) from e
    latency_ms = int((time.monotonic() - started_at) * 1000)

    with db() as pg, pg.transaction(), pg.cursor() as cur:
        moves_q.save_explanation(cur, sid, ply, intent, rationale)
    try:
        with db() as pg, pg.transaction(), pg.cursor() as cur:
            llm_calls_q.save_explanation(
                cur, sid, ply, intent, rationale, usage, latency_ms
            )
    except Exception:
        logger.exception("explain_move: could_not_persist_analysis sid=%s", sid)
    return {"intent": intent, "rationale": rationale}
