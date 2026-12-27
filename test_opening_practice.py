import chess
import pytest

from core.opening_academy import (
    advance_opponent_mainline,
    get_opening_practice_session,
    get_opening_chapters,
    import_lichess_study,
    position_for_path,
    save_opening_practice_session,
    validate_repertoire_move,
)
from core.puzzle_training import save_lichess_connection
from database import db
from ui.opening_academy import (
    _advance_practice_opponent,
    _choose_opponent_branch,
    _process_repertoire_move,
    _show_practice_explanation,
    _start_repertoire_practice,
)


STUDY_ID = "PrAcT123"
PGN = """[Event "Practice"]
[ChapterName "Main line"]

1. e4 {Central control.} e5 (1... c5 {Sicilian alternative.}) 2. Nf3 Nc6 *
"""


def _init_test_db(monkeypatch, directory):
    monkeypatch.setattr(db, "DATABASE_PATH", directory / "practice.sqlite")
    monkeypatch.setattr(db, "DATA_DIR", directory)
    db.init_database()


def test_repertoire_move_validation_separates_illegal_from_uncovered():
    initial = chess.Board().fen()

    illegal = validate_repertoire_move(PGN, [], initial, "e2e5")
    assert illegal["status"] == "illegal_move"

    uncovered = validate_repertoire_move(PGN, [], initial, "d2d4")
    assert uncovered["status"] == "not_covered"
    assert chess.Board(uncovered["fen"]).piece_at(chess.D4) == chess.Piece(
        chess.PAWN, chess.WHITE
    )
    assert [move["uci"] for move in uncovered["alternatives"]] == ["e2e4"]

    matched = validate_repertoire_move(PGN, [], initial, "e2e4")
    assert matched["status"] == "matched"
    assert matched["path"] == [0]
    assert matched["move"]["comment"] == "Central control."


def test_repertoire_move_validation_checks_fen_and_promotion():
    moved = validate_repertoire_move(PGN, [], chess.Board().fen(), "e2e4")
    stale = validate_repertoire_move(PGN, [], moved["fen"], "d7d5")
    assert stale["status"] == "stale_position"

    promotion_pgn = """[Event "Promotion"]
[SetUp "1"]
[FEN "7k/P7/8/8/8/8/8/7K w - - 0 1"]

1. a8=Q+ *
"""
    fen = chess.Board("7k/P7/8/8/8/8/8/7K w - - 0 1").fen()
    result = validate_repertoire_move(promotion_pgn, [], fen, "a7a8q")
    assert result["status"] == "matched"
    assert chess.Board(result["fen"]).piece_at(chess.A8) == chess.Piece(
        chess.QUEEN, chess.WHITE
    )


def test_mainline_opponent_response_and_alternative_branch_paths():
    after_white = validate_repertoire_move(PGN, [], chess.Board().fen(), "e2e4")
    response = advance_opponent_mainline(
        PGN,
        after_white["path"],
        after_white["fen"],
        "white",
    )
    assert [move["uci"] for move in response["moves"]] == ["e7e5"]
    assert response["path"] == [0, 0]
    assert chess.Board(response["fen"]).turn == chess.WHITE

    alternative = position_for_path(PGN, [0, 1])
    assert alternative.peek().uci() == "c7c5"


def test_full_guided_sequence_and_opponent_alternative_branch():
    chapter = {"pgn": PGN}
    state = _start_repertoire_practice(chapter, "white", "guided")
    assert state["fen"] == chess.Board().fen()
    _process_repertoire_move(chapter, state, "e2e4")
    assert state["path"] == [0, 0]
    assert state["opponent_response"]["uci"] == "e7e5"
    assert chess.Board(state["fen"]).turn == chess.WHITE
    _process_repertoire_move(chapter, state, "g1f3")
    assert state["path"] == [0, 0, 0, 0]
    assert state["opponent_response"]["san"] == "Nc6"
    assert state["complete"]

    branched = _start_repertoire_practice(chapter, "white", "guided")
    _process_repertoire_move(chapter, branched, "e2e4")
    _choose_opponent_branch(chapter, branched, 1)
    assert branched["path"] == [0, 1]
    assert branched["opponent_response"]["san"] == "c5"
    assert chess.Board(branched["fen"]).turn == chess.WHITE


def test_legal_uncovered_move_can_be_undone_and_modes_control_reveal():
    chapter = {"pgn": PGN}
    state = _start_repertoire_practice(chapter, "white", "test")
    _process_repertoire_move(chapter, state, "d2d4")
    assert state["feedback"]["status"] == "not_covered"
    assert state["out_of_repertoire"]
    assert chess.Board(state["fen"]).piece_at(chess.D4) == chess.Piece(
        chess.PAWN, chess.WHITE
    )
    assert state["undo_snapshot"]["fen"] == chess.Board().fen()

    assert _show_practice_explanation("guided", None)
    assert not _show_practice_explanation("test", None)
    assert _show_practice_explanation("test", "matched")
    assert _show_practice_explanation("test", "not_covered")


def test_practice_session_persists_and_resumes(tmp_path, monkeypatch):
    _init_test_db(monkeypatch, tmp_path)
    import_lichess_study(STUDY_ID, "Practice opening", PGN)
    chapter_id = get_opening_chapters(STUDY_ID)[0]["chapter_id"]
    session_id = "practice-session"
    fen = chess.Board().fen()
    state = {"feedback": None, "out_of_repertoire": False}
    save_opening_practice_session(
        "Alice",
        session_id,
        STUDY_ID,
        chapter_id,
        "white",
        "guided",
        [],
        fen,
        [fen],
        state,
    )

    restored = get_opening_practice_session("alice", STUDY_ID, chapter_id)
    assert restored["session_id"] == session_id
    assert restored["side"] == "white"
    assert restored["mode"] == "guided"
    assert restored["node_path"] == []
    assert restored["fen"] == fen
    assert restored["completed_positions"] == [fen]
    assert restored["state"] == state
    with pytest.raises(ValueError, match="FEN"):
        save_opening_practice_session(
            "Alice",
            "invalid-session",
            STUDY_ID,
            chapter_id,
            "white",
            "guided",
            [],
            "not a FEN",
            [],
            {},
        )


def test_lichess_connection_persists_only_token_fingerprint(tmp_path, monkeypatch):
    _init_test_db(monkeypatch, tmp_path)
    save_lichess_connection(
        "Alice",
        {"username": "LichessUser", "puzzle_rating": 1700},
        token="private-token",
    )
    with db.get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM lichess_connections"
        ).fetchone()
    assert row["token_fingerprint"]
    assert "private-token" not in repr(dict(row))
