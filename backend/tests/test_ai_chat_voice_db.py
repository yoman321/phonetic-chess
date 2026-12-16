"""plans/ai-chat-voice.md, Change 1, gate G12 (integration tier, real Postgres).

The real `select_last_move` must carry the human's typed text, and `ai_turn`
must hand it to the AI's call as `heard`.
"""
import pytest

from controller_operations import sessions_ops
from controller_operations.helpers import AI_TOKEN_PREFIX
from queries import moves as moves_q
from tests.conftest import RUN_ID, FakeSocketIO
from tests.test_single_player_ai import _human_path_spy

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
        return ("e7e5", "a tone", "hey")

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
