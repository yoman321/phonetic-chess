"""SQL queries against the `moves` table."""


def insert_move(
    cur, sid, ply, uci, san, tone_summary=None, player_text=None,
    pre_move_fen=None, prior_tone=None, ai_line=None,
):
    # ai_line is named only when there is one, so human and fallback moves
    # still work on a database that has not been given the column yet.
    if ai_line is None:
        cur.execute(
            "INSERT INTO moves (session_id, ply, uci, san, tone_summary, "
            "player_text, pre_move_fen, prior_tone) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (sid, ply, uci, san, tone_summary, player_text, pre_move_fen,
             prior_tone),
        )
        return
    cur.execute(
        "INSERT INTO moves (session_id, ply, uci, san, tone_summary, "
        "player_text, pre_move_fen, prior_tone, ai_line) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (sid, ply, uci, san, tone_summary, player_text, pre_move_fen,
         prior_tone, ai_line),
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
