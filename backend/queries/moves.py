"""SQL queries against the `moves` table."""


def insert_move(
    cur, sid, ply, uci, san, tone_summary=None, player_text=None,
    pre_move_fen=None, prior_tone=None, ai_line=None, chat_summary=None,
):
    # ai_line and chat_summary are named only when set, so human and fallback
    # moves still work on a database that has not been given the columns yet.
    columns = ["session_id", "ply", "uci", "san", "tone_summary",
               "player_text", "pre_move_fen", "prior_tone"]
    params = [sid, ply, uci, san, tone_summary, player_text, pre_move_fen,
              prior_tone]
    for name, value in (("ai_line", ai_line), ("chat_summary", chat_summary)):
        if value is not None:
            columns.append(name)
            params.append(value)
    cur.execute(
        f"INSERT INTO moves ({', '.join(columns)}) "
        f"VALUES ({', '.join(['%s'] * len(params))})",
        tuple(params),
    )


def select_last_move(cur, sid):
    """Return (ply, uci, san, tone_summary, player_text) for the latest move, or None."""
    cur.execute(
        "SELECT ply, uci, san, tone_summary, player_text FROM moves "
        "WHERE session_id = %s ORDER BY ply DESC LIMIT 1",
        (sid,),
    )
    return cur.fetchone()


def select_chat_before(cur, sid, before_ply, human_parity, limit):
    """Newest first: rows before `before_ply` that carry a chat line.

    A human row (ply parity `human_parity`) with typed text, or an AI row with
    a stored line. AI rows with only a mood, and drag moves, take no slot.
    """
    cur.execute(
        "SELECT ply, player_text, ai_line FROM moves "
        "WHERE session_id = %s AND ply < %s AND (ai_line IS NOT NULL "
        "OR (mod(ply, 2) = %s AND player_text IS NOT NULL)) "
        "ORDER BY ply DESC LIMIT %s",
        (sid, before_ply, human_parity, limit),
    )
    return cur.fetchall()


def select_latest_chat_summary(cur, sid, before_ply, ai_parity):
    """The AI's latest non-NULL chat notes before `before_ply`, or None.

    Only rows of ply parity `ai_parity`: the AI's own rows.
    """
    cur.execute(
        "SELECT chat_summary FROM moves "
        "WHERE session_id = %s AND ply < %s AND mod(ply, 2) = %s "
        "AND chat_summary IS NOT NULL ORDER BY ply DESC LIMIT 1",
        (sid, before_ply, ai_parity),
    )
    return cur.fetchone()


def get_for_explain(cur, session_id, ply):
    cur.execute(
        "SELECT uci, san, player_text, pre_move_fen, prior_tone, intent, rationale "
        "FROM moves WHERE session_id = %s AND ply = %s",
        (session_id, ply),
    )
    return cur.fetchone()


def save_explanation(cur, session_id, ply, intent, rationale):
    cur.execute(
        "UPDATE moves SET intent = %s, rationale = %s "
        "WHERE session_id = %s AND ply = %s",
        (intent, rationale, session_id, ply),
    )
