"""plans/ai-chat-voice.md, gates G12, G18 and G21 (integration tier, real Postgres).

G12: the real `select_last_move` must carry the human's typed text, and
`ai_turn` must hand it to the AI's call as `heard`. G18 and G21 (Change 4): the
AI's line is stored in `moves.ai_line`, and the real chat query hands the AI
only this game's typed text and AI lines.
"""
import pathlib

import chess
import pytest

from controller_operations import sessions_ops
from controller_operations.engine import rank_moves
from controller_operations.helpers import AI_TOKEN_PREFIX
from queries import moves as moves_q
from tests.conftest import RUN_ID, FakeSocketIO
from tests.test_single_player_ai import _human_path_spy, expected_mood

pytestmark = pytest.mark.integration

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


@pytest.fixture
def cleanup(pgdb):
    sids = []
    yield sids
    for sid in sids:
        with pgdb.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE id = %s", (sid,))
            cur.execute("DELETE FROM llm_calls WHERE session_id = %s", (sid,))


def _game_after_e4(pgdb, cleanup, name, player_text):
    """An AI game, AI black, after the human's 1.e4 with `player_text`."""
    sid = f"{name}-{RUN_ID}"
    with pgdb.cursor() as cur:
        cur.execute(
            "INSERT INTO sessions (id, fen, white_token, black_token) "
            "VALUES (%s, %s, %s, %s)",
            (sid, AFTER_E4, f"w-{sid}", AI_TOKEN_PREFIX + "x" * 32),
        )
        cur.execute(
            "INSERT INTO moves (session_id, ply, uci, san, player_text) "
            "VALUES (%s, 1, 'e2e4', 'e4', %s)",
            (sid, player_text),
        )
    cleanup.append(sid)
    return sid


def _recording_ai(monkeypatch):
    calls = []

    def _fake(*args, **kwargs):
        calls.append(kwargs)
        return ("e7e5", "a tone", "hey", None)

    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _fake)
    return calls


def test_g12_the_real_query_carries_the_human_words(
    app_module, pgdb, cleanup, monkeypatch
):
    sid = _game_after_e4(pgdb, cleanup, "ai-heard", "hi there")
    with pgdb.cursor() as cur:
        assert moves_q.select_last_move(cur, sid).get("player_text") == "hi there"

    calls = _recording_ai(monkeypatch)
    human_calls = _human_path_spy(monkeypatch)
    sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)
    assert len(calls) == 1
    assert calls[0].get("heard") == "hi there"
    assert human_calls == []

    sid = _game_after_e4(pgdb, cleanup, "ai-drag", None)
    calls = _recording_ai(monkeypatch)
    sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)
    assert len(calls) == 1
    assert "heard" in calls[0] and calls[0]["heard"] is None


# --- Change 4: the AI remembers the chat ------------------------------------

SCHEMA_SQL = pathlib.Path(__file__).resolve().parents[1] / "schema.sql"


def _ai_line_column(pgdb):
    with pgdb.cursor() as cur:
        cur.execute(
            "SELECT data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_name = 'moves' AND column_name = 'ai_line'"
        )
        return cur.fetchall()


def _game(pgdb, cleanup, name, rows):
    """An AI game, AI black. `rows` is (san, player_text, ai_line) per ply."""
    sid = f"{name}-{RUN_ID}"
    board = chess.Board()
    moves = []
    for ply, (san, text, line) in enumerate(rows, start=1):
        move = board.parse_san(san)
        moves.append((sid, ply, move.uci(), san, text, line))
        board.push(move)
    with pgdb.cursor() as cur:
        cur.execute(
            "INSERT INTO sessions (id, fen, white_token, black_token) "
            "VALUES (%s, %s, %s, %s)",
            (sid, board.fen(), f"w-{sid}", AI_TOKEN_PREFIX + "x" * 32),
        )
        cur.executemany(
            "INSERT INTO moves (session_id, ply, uci, san, player_text, ai_line) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            moves,
        )
    cleanup.append(sid)
    return sid, board


def _row(pgdb, sid, ply):
    with pgdb.cursor() as cur:
        cur.execute(
            "SELECT player_text, ai_line FROM moves WHERE session_id = %s AND ply = %s",
            (sid, ply),
        )
        r = cur.fetchone()
    return (r["player_text"], r["ai_line"])


def _recording_chat_ai(monkeypatch, board, say):
    calls = []

    def _fake(*args, **kwargs):
        calls.append(kwargs)
        return (rank_moves(board)[0][0], "a tone", say, None)

    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _fake)
    return calls


# --- G18: the real column ------------------------------------------------------

def test_g18_ai_line_is_a_nullable_text_column_kept_on_reapply(
    app_module, pgdb, cleanup
):
    assert [tuple(r.values()) for r in _ai_line_column(pgdb)] == [("text", "YES", None)]

    sid, _b = _game(pgdb, cleanup, "ai-line-kept", [("e4", "hi", None), ("e5", "bold", "kept")])
    with pgdb.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM moves")
        before = cur.fetchone()["n"]
        sql = SCHEMA_SQL.read_text()
        cur.execute(sql)
        cur.execute(sql)
        cur.execute("SELECT count(*) AS n FROM moves")
        assert cur.fetchone()["n"] == before
    assert _row(pgdb, sid, 2) == ("bold", "kept")


@pytest.mark.parametrize("outcome", ["line", "no_line", "raises"])
def test_g18_ai_turn_stores_the_line_or_null(
    app_module, pgdb, cleanup, monkeypatch, outcome
):
    assert _ai_line_column(pgdb), "moves.ai_line does not exist"
    sid, board = _game(pgdb, cleanup, f"ai-line-{outcome}", [("e4", "hi", None)])
    calls = []

    def _fake(*args, **kwargs):
        calls.append(kwargs)
        if outcome == "raises":
            raise RuntimeError("provider down")
        return ("e7e5", "a tone", "Hey! How are you?" if outcome == "line" else None, None)

    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _fake)
    human_calls = _human_path_spy(monkeypatch)
    sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)

    assert len(calls) == 1
    assert human_calls == []
    expected = {
        "line": (expected_mood(sid), "Hey! How are you?"),
        "no_line": (expected_mood(sid), None),
        "raises": (None, None),
    }[outcome]
    assert _row(pgdb, sid, 2) == expected
    assert _row(pgdb, sid, 1) == ("hi", None)


# --- G21: the real query remembers the right lines ---------------------------

def test_g21a_the_real_query_reads_only_this_games_chat(
    app_module, pgdb, cleanup, monkeypatch
):
    assert _ai_line_column(pgdb), "moves.ai_line does not exist"
    sid, board = _game(pgdb, cleanup, "ai-chat", [
        ("e4", "hi", None),
        ("e5", "bold", "Hey! How are you?"),
        ("Nf3", None, None),
        ("Nc6", "bold", None),
        ("Bc4", "good, you?", None),
    ])
    with pgdb.cursor() as cur:
        cur.execute(
            "INSERT INTO llm_calls (session_id, ply, model, reasoning_effort, "
            "max_retries, sdk_max_retries, fen, player_text, candidate_ucis, "
            "outcome, attempts, latency_ms) VALUES "
            "(%s, 4, 'm', 'none', 3, 3, 'f', 'LEAK-CALL', %s, 'ok', 1, 10) "
            "RETURNING id",
            (sid, ["e7e5"]),
        )
        call_id = cur.fetchone()["id"]
        cur.execute(
            "INSERT INTO llm_call_attempts (call_id, attempt, outcome, latency_ms, "
            "raw_content) VALUES (%s, 1, 'ok', 5, %s)",
            (call_id, '{"say":"LEAK-RAW"}'),
        )
    _game(pgdb, cleanup, "ai-chat-other", [("e4", "OTHER-GAME", None),
                                           ("e5", "bold", "OTHER-LINE")])

    calls = _recording_chat_ai(monkeypatch, board, "Good! Glad you're here.")
    human_calls = _human_path_spy(monkeypatch)
    sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)

    assert len(calls) == 1
    assert human_calls == []
    kwargs = calls[0]
    assert [tuple(p) for p in kwargs["chat"]] == [("them", "hi"), ("you", "Hey! How are you?")]
    assert kwargs["heard"] == "good, you?"
    for leak in ("LEAK-CALL", "LEAK-RAW", "OTHER-GAME", "OTHER-LINE"):
        assert leak not in repr(kwargs), leak
    assert _row(pgdb, sid, 6) == (expected_mood(sid), "Good! Glad you're here.")
    assert _row(pgdb, sid, 4) == ("bold", None)


def test_g21b_mood_only_rows_take_no_slot(app_module, pgdb, cleanup, monkeypatch):
    assert _ai_line_column(pgdb), "moves.ai_line does not exist"
    sans = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "c3", "Nf6", "d3", "d6",
            "O-O", "O-O", "Re1", "a6", "Nbd2", "h6", "Nf1"]
    rows = [("e4", "hi", None), ("e5", "bold", "Hey! How are you?")]
    for ply, san in enumerate(sans[2:16], start=3):
        rows.append((san, None, None) if ply % 2 else (san, "bold", None))
    rows.append(("Nf1", "still there?", None))
    assert len(rows) == 17
    assert sum(1 for p, r in enumerate(rows, 1) if p % 2 == 0 and r[2] is None) == 7
    sid, board = _game(pgdb, cleanup, "ai-chat-window", rows)

    calls = _recording_chat_ai(monkeypatch, board, "Still here!")
    human_calls = _human_path_spy(monkeypatch)
    sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)

    assert len(calls) == 1
    assert human_calls == []
    assert [tuple(p) for p in calls[0]["chat"]] == [("them", "hi"), ("you", "Hey! How are you?")]
    assert calls[0]["heard"] == "still there?"


# --- Change 5: the AI keeps notes on the chat -------------------------------

NINE = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "c3", "Nf6", "d3"]


def _summary_column(pgdb):
    with pgdb.cursor() as cur:
        cur.execute(
            "SELECT data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_name = 'moves' AND column_name = 'chat_summary'"
        )
        return cur.fetchall()


def _game5(pgdb, cleanup, name, rows):
    """An AI game, AI black. `rows` is (san, player_text, ai_line, chat_summary)."""
    sid = f"{name}-{RUN_ID}"
    board = chess.Board()
    moves = []
    for ply, (san, text, line, notes) in enumerate(rows, start=1):
        move = board.parse_san(san)
        moves.append((sid, ply, move.uci(), san, text, line, notes))
        board.push(move)
    with pgdb.cursor() as cur:
        cur.execute(
            "INSERT INTO sessions (id, fen, white_token, black_token) "
            "VALUES (%s, %s, %s, %s)",
            (sid, board.fen(), f"w-{sid}", AI_TOKEN_PREFIX + "x" * 32),
        )
        cur.executemany(
            "INSERT INTO moves (session_id, ply, uci, san, player_text, ai_line, "
            "chat_summary) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            moves,
        )
    cleanup.append(sid)
    return sid, board


def _row3(pgdb, sid, ply):
    with pgdb.cursor() as cur:
        cur.execute(
            "SELECT player_text, ai_line, chat_summary FROM moves "
            "WHERE session_id = %s AND ply = %s",
            (sid, ply),
        )
        r = cur.fetchone()
    return (r["player_text"], r["ai_line"], r["chat_summary"])


def test_g26a_chat_summary_is_a_nullable_text_column_kept_on_reapply(
    app_module, pgdb, cleanup
):
    assert [tuple(r.values()) for r in _summary_column(pgdb)] == [("text", "YES", None)]
    sid, _b = _game5(pgdb, cleanup, "notes-kept",
                     [("e4", "hi", None, None), ("e5", "bold", "hey", "kept")])
    with pgdb.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM moves")
        before = cur.fetchone()["n"]
        sql = SCHEMA_SQL.read_text()
        cur.execute(sql)
        cur.execute(sql)
        cur.execute("SELECT count(*) AS n FROM moves")
        assert cur.fetchone()["n"] == before
    assert _row3(pgdb, sid, 2) == ("bold", "hey", "kept")


def test_g26b_the_query_reads_the_latest_ai_notes_before_the_ply(
    app_module, pgdb, cleanup
):
    assert _summary_column(pgdb), "moves.chat_summary does not exist"
    notes = {2: "S2", 4: "S4", 5: "HUMAN-ROW", 8: "S8"}
    rows = [(san, None, None, notes.get(ply)) for ply, san in enumerate(NINE, start=1)]
    sid, _b = _game5(pgdb, cleanup, "notes-query", rows)
    _game5(pgdb, cleanup, "notes-other",
           [("e4", None, None, None), ("e5", None, None, "OTHER-GAME")])

    def latest(before, parity):
        with pgdb.cursor() as cur:
            r = moves_q.select_latest_chat_summary(cur, sid, before, parity)
        return r["chat_summary"] if r else None

    assert latest(8, 0) == "S4"
    assert latest(10, 0) == "S8"
    assert latest(4, 0) == "S2"
    assert latest(2, 0) is None
    assert latest(8, 1) == "HUMAN-ROW"


@pytest.mark.parametrize("notes", ["NEW", None], ids=["notes", "no_notes"])
def test_g26c_ai_turn_sends_the_latest_notes_and_stores_its_own(
    app_module, pgdb, cleanup, monkeypatch, notes
):
    assert _summary_column(pgdb), "moves.chat_summary does not exist"
    sid, board = _game5(pgdb, cleanup, f"notes-turn-{notes}", [
        ("e4", "hi", None, None),
        ("e5", "bold", "Hey!", "They said hi."),
        ("Nf3", "just got back from work", None, None),
        ("Nc6", "bold", "Welcome back!", "LATEST: back from work."),
        ("Bc4", "fine", None, "HUMAN-ROW"),
        ("Bc5", "bold", None, None),
        ("c3", "what was I doing?", None, None),
    ])
    with pgdb.cursor() as cur:
        cur.execute(
            "INSERT INTO llm_calls (session_id, ply, model, reasoning_effort, "
            "max_retries, sdk_max_retries, fen, player_text, candidate_ucis, "
            "outcome, attempts, latency_ms) VALUES "
            "(%s, 6, 'm', 'none', 3, 3, 'f', 'LEAK-CALL', %s, 'ok', 1, 10) "
            "RETURNING id",
            (sid, ["e7e5"]),
        )
        call_id = cur.fetchone()["id"]
        cur.execute(
            "INSERT INTO llm_call_attempts (call_id, attempt, outcome, latency_ms, "
            "raw_content) VALUES (%s, 1, 'ok', 5, %s)",
            (call_id, '{"chat_summary":"LEAK-RAW"}'),
        )
    _game5(pgdb, cleanup, f"notes-turn-other-{notes}",
           [("e4", None, None, None), ("e5", None, None, "OTHER-GAME")])

    calls = []

    def _fake(*args, **kwargs):
        calls.append(kwargs)
        return (rank_moves(board)[0][0], "a tone", "You were at work!", notes)

    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _fake)
    human_calls = _human_path_spy(monkeypatch)
    sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)

    assert len(calls) == 1
    assert human_calls == []
    kwargs = calls[0]
    assert kwargs["prior_chat_summary"] == "LATEST: back from work."
    assert [tuple(p) for p in kwargs["chat"]] == [
        ("them", "hi"), ("you", "Hey!"), ("them", "just got back from work"),
        ("you", "Welcome back!"), ("them", "fine")]
    for leak in ("LEAK-CALL", "LEAK-RAW", "OTHER-GAME", "HUMAN-ROW"):
        assert leak not in repr(kwargs), leak
    assert _row3(pgdb, sid, 8) == (expected_mood(sid), "You were at work!", notes)
    assert _row3(pgdb, sid, 4)[2] == "LATEST: back from work."


def test_g26d_the_window_is_the_last_five_lines(app_module, pgdb, cleanup, monkeypatch):
    assert _summary_column(pgdb), "moves.chat_summary does not exist"
    rows = []
    for ply, san in enumerate(NINE, start=1):
        if ply % 2:
            rows.append((san, f"h{ply}", None, None))
        else:
            rows.append((san, "bold", f"a{ply}", None))
    sid, board = _game5(pgdb, cleanup, "notes-window", rows)
    calls = _recording_chat_ai(monkeypatch, board, "ok")
    _human_path_spy(monkeypatch)
    sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)
    assert len(calls) == 1
    assert [tuple(p) for p in calls[0]["chat"]] == [
        ("you", "a4"), ("them", "h5"), ("you", "a6"), ("them", "h7"), ("you", "a8")]
