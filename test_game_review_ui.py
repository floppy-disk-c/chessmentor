from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import sqlite3

import chess
import pytest

from database import db
import ui.game_review as game_review_module
from ui.game_review import (
    _classification_label,
    _build_board_transition,
    _handle_review_board_ply_change,
    _clamp_move_index,
    _position_for_ply,
    _render_review_board_component,
    _show_active_review,
    _render_board,
    _review_moves,
)


def test_review_moves_builds_static_san_list_and_attaches_lessons():
    pgn = '[Event "Review"]\n\n1. e4 e5 2. Nf3 Nc6 *'
    lesson = {
        "ply_index": 3,
        "classification": "Mistake",
        "recommended_move": "Nc3",
    }

    moves = _review_moves(pgn, [lesson])

    assert [move["san"] for move in moves] == ["e4", "e5", "Nf3", "Nc6"]
    assert [move["color"] for move in moves] == [
        "White",
        "Black",
        "White",
        "Black",
    ]
    assert moves[2]["move_number"] == 2
    assert chess.Board(moves[2]["fen"]).turn == chess.WHITE
    assert chess.Board(moves[2]["fen_after"]).piece_at(chess.F3).symbol() == "N"
    assert moves[2]["from_square"] == "g1"
    assert moves[2]["to_square"] == "f3"
    assert moves[2]["lesson"] is lesson
    assert moves[3]["lesson"] is None


def test_review_moves_rejects_invalid_pgn():
    try:
        _review_moves("", [])
    except ValueError as error:
        assert "Could not read" in str(error)
    else:
        raise AssertionError("Invalid PGN should be rejected.")


def test_position_for_ply_returns_initial_and_exact_final_positions():
    pgn = '[Event "Review"]\n\n1. e4 e5 2. Nf3 Nc6 *'

    initial = _position_for_ply(pgn, 0)
    after_four = _position_for_ply(pgn, 4)

    assert initial.fen() == chess.Board().fen()
    assert initial.piece_at(chess.E2).symbol() == "P"
    assert after_four.piece_at(chess.E4).symbol() == "P"
    assert after_four.piece_at(chess.E5).symbol() == "p"
    assert after_four.piece_at(chess.F3).symbol() == "N"
    assert after_four.piece_at(chess.C6).symbol() == "n"


def test_position_for_ply_handles_capture_and_castling():
    capture_pgn = '[Event "Capture"]\n\n1. e4 d5 2. exd5 *'
    capture_board = _position_for_ply(capture_pgn, 3)
    assert capture_board.piece_at(chess.D5).symbol() == "P"
    assert capture_board.piece_at(chess.E4) is None

    castling_pgn = (
        '[Event "Castling"]\n\n'
        '1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O *'
    )
    castling_board = _position_for_ply(castling_pgn, 7)
    assert castling_board.piece_at(chess.G1).symbol() == "K"
    assert castling_board.piece_at(chess.F1).symbol() == "R"
    assert castling_board.piece_at(chess.H1) is None


def test_position_for_ply_handles_en_passant_and_promotion():
    en_passant_pgn = '[Event "En passant"]\n\n1. e4 a6 2. e5 d5 3. exd6 *'
    en_passant_board = _position_for_ply(en_passant_pgn, 5)
    assert en_passant_board.piece_at(chess.D6).symbol() == "P"
    assert en_passant_board.piece_at(chess.D5) is None
    assert en_passant_board.piece_at(chess.E5) is None

    promotion_pgn = (
        '[Event "Promotion"]\n\n'
        '1. a4 h5 2. a5 h4 3. a6 h3 4. axb7 hxg2 5. bxa8=Q gxh1=Q *'
    )
    promotion_board = _position_for_ply(promotion_pgn, 10)
    assert promotion_board.piece_at(chess.A8).symbol() == "Q"
    assert promotion_board.piece_at(chess.H1).symbol() == "q"


@pytest.mark.parametrize(
    ("index", "count", "expected"),
    [
        (-20, 40, 0),
        ("invalid", 40, 0),
        (3, 40, 3),
        (99, 40, 39),
        (10, 0, 0),
    ],
)
def test_clamp_move_index_bounds(index, count, expected):
    assert _clamp_move_index(index, count) == expected


def test_board_transition_normal_move_has_exact_fens():
    pgn = '[Event "Review"]\n\n1. e4 e5 *'
    moves = _review_moves(pgn, [])
    transition = _build_board_transition(
        moves,
        old_index=0,
        selected_index=1,
        flipped=False,
    )
    assert transition["direction"] == "forward"
    assert transition["source"] == "e7"
    assert transition["destination"] == "e5"
    assert chess.Board(transition["new_fen"]).piece_at(chess.E5).symbol() == "p"


def test_board_transition_capture_en_passant_castling_and_promotion():
    capture_moves = _review_moves(
        '[Event "Capture"]\n\n1. e4 d5 2. exd5 *',
        [],
    )
    capture = _build_board_transition(
        capture_moves,
        old_index=1,
        selected_index=2,
        flipped=False,
    )
    assert capture["direction"] == "forward"
    assert capture["capture_square"] == "d5"

    en_passant_moves = _review_moves(
        '[Event "En passant"]\n\n1. e4 a6 2. e5 d5 3. exd6 *',
        [],
    )
    en_passant = _build_board_transition(
        en_passant_moves,
        old_index=4,
        selected_index=5,
        flipped=False,
    )
    assert en_passant["capture_square"] == "d5"

    castling_moves = _review_moves(
        '[Event "Castling"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O *',
        [],
    )
    castling = _build_board_transition(
        castling_moves,
        old_index=6,
        selected_index=7,
        flipped=False,
    )
    assert castling["castling_rooks"] == {
        "source": "h1",
        "destination": "f1",
    }

    promotion_moves = _review_moves(
        '[Event "Promotion"]\n\n1. a4 h5 2. a5 h4 3. a6 h3 4. axb7 hxg2 5. bxa8=Q gxh1=Q *',
        [],
    )
    promotion = _build_board_transition(
        promotion_moves,
        old_index=7,
        selected_index=8,
        flipped=True,
    )
    assert promotion["orientation"] == "black"
    assert promotion["promotion"] == "Q"


def test_board_transition_reverse_and_distant_navigation():
    moves = _review_moves(
        '[Event "Navigation"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bb5 *',
        [],
    )
    reverse = _build_board_transition(
        moves,
        old_index=2,
        selected_index=1,
        flipped=False,
    )
    assert reverse["direction"] == "reverse"
    assert reverse["source"] == "g1"
    assert reverse["destination"] == "f3"

    distant = _build_board_transition(
        moves,
        old_index=0,
        selected_index=5,
        flipped=False,
    )
    assert distant["direction"] == "none"
    assert distant["adjacent"] is False


def _saved_game_review(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "games.db")
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    db.init_database()
    db.save_games(
        [{
            "game_id": "alice-game",
            "white": "Alice",
            "black": "Opponent",
            "result": "1-0",
            "pgn": '[Event "Review"]\n\n1. e4 e5 *',
            "date": "2025.01.01",
        }],
        "Alice",
    )
    selected_game = db.get_recent_games(
        username="Alice",
        include_pgn=False,
    )[0]
    original_lessons = [{
        "ply_index": 1,
        "classification": "Mistake",
        "explanation": "Previously saved explanation.",
    }]
    db.save_game_review(
        "Alice",
        "alice-game",
        original_lessons,
        rating=1200,
    )
    return selected_game, original_lessons


def _run_reanalysis(
    selected_game,
    *,
    coach_return_value=None,
    coach_error=None,
    analysis_in_progress=False,
    groq_response=None,
    parsed_explanations=None,
    llm_enabled=False,
):
    fake_st = MagicMock()
    fake_st.session_state = {"active_chess_com_username": "Alice"}
    if analysis_in_progress:
        fake_st.session_state[
            f"game_review_analysis:alice:{selected_game['id']}"
        ] = True
    fake_st.columns.side_effect = lambda *args, **kwargs: [
        MagicMock(),
        MagicMock(),
    ]
    fake_st.button.side_effect = lambda label, *args, **kwargs: (
        label == "Re-analyze Game"
    )
    analysis = [{
        "move_id": "M001",
        "ply_index": 1,
        "move_number": 1,
        "player": "White",
        "played_move": "e4",
        "classification": "Mistake",
        "should_explain": True,
        "fen": chess.Board().fen(),
    }]

    with (
        patch("ui.game_review.st", fake_st),
        patch("ui.game_review._panel_styles"),
        patch(
            "ui.game_review._game_selector",
            return_value=(selected_game, "Alice"),
        ),
        patch(
            "ui.game_review.get_game_pgn",
            return_value='[Event "Review"]\n\n1. e4 e5 *',
        ),
        patch(
            "ui.game_review.analyze_game_for_review",
            return_value=analysis,
            side_effect=coach_error,
        ) as analyze,
        patch(
            "ui.game_review.build_game_lessons",
            return_value=coach_return_value,
        ) as build_lessons,
        patch("ui.game_review.save_review_packet") as save_packet,
        patch(
            "ui.game_review.is_llm_enabled",
            return_value=llm_enabled,
        ),
        patch(
            "ui.game_review.get_llm_provider",
            return_value="groq" if llm_enabled else "ollama",
        ),
        patch(
            "ui.game_review.generate_game_response",
            return_value=groq_response,
        ) as generate_response,
        patch(
            "ui.game_review.parse_review_response",
            return_value=SimpleNamespace(
                explanations=parsed_explanations or [],
            ),
        ) as parse_response,
        patch("ui.game_review._review_moves", return_value=[]),
        patch("ui.game_review._show_summary"),
    ):
        from ui.game_review import show_game_review

        show_game_review()

    return (
        analyze,
        build_lessons,
        save_packet,
        generate_response,
        parse_response,
    )


def test_reanalyze_bypasses_cache_and_replaces_saved_review(
    tmp_path,
    monkeypatch,
):
    selected_game, original_lessons = _saved_game_review(tmp_path, monkeypatch)
    regenerated_lessons = [{
        "ply_index": 1,
        "classification": "Mistake",
        "explanation": "Newly generated explanation.",
        "explanation_source": "groq",
    }]

    analyze, build_lessons, save_packet, _, _ = _run_reanalysis(
        selected_game,
        coach_return_value=regenerated_lessons,
    )

    analyze.assert_called_once()
    build_lessons.assert_called_once()
    save_packet.assert_called_once()
    assert build_lessons.call_args.kwargs["provider_explanations"] == {}
    saved_review = db.get_game_review("Alice", "alice-game")
    assert saved_review["lessons"] == regenerated_lessons
    assert saved_review["lessons"] != original_lessons
    assert saved_review["rating"] == 1200


def test_failed_reanalysis_preserves_saved_review(tmp_path, monkeypatch):
    selected_game, original_lessons = _saved_game_review(tmp_path, monkeypatch)

    analyze, _, _, _, _ = _run_reanalysis(
        selected_game,
        coach_error=RuntimeError("analysis failed"),
    )

    analyze.assert_called_once()
    saved_review = db.get_game_review("Alice", "alice-game")
    assert saved_review["lessons"] == original_lessons
    assert saved_review["rating"] == 1200


def test_reanalysis_does_not_run_again_while_analysis_is_in_progress(
    tmp_path,
    monkeypatch,
):
    selected_game, original_lessons = _saved_game_review(tmp_path, monkeypatch)

    analyze, _, _, _, _ = _run_reanalysis(
        selected_game,
        analysis_in_progress=True,
    )

    analyze.assert_not_called()
    assert db.get_game_review("Alice", "alice-game")["lessons"] == (
        original_lessons
    )


def test_reanalysis_maps_game_response_by_move_id_into_lessons(
    tmp_path,
    monkeypatch,
):
    selected_game, _ = _saved_game_review(tmp_path, monkeypatch)
    parsed = [{
        "move_id": "M001",
        "ply_number": 1,
        "explanation": "Mapped game-level explanation.",
    }]
    _, build_lessons, _, generate_response, parse_response = _run_reanalysis(
        selected_game,
        coach_return_value=[{
            "move_id": "M001",
            "ply_index": 1,
            "classification": "Mistake",
            "explanation": "Mapped game-level explanation.",
            "explanation_source": "groq",
        }],
        groq_response='{"raw":"provider response"}',
        parsed_explanations=parsed,
        llm_enabled=True,
    )

    generate_response.assert_called_once()
    parse_response.assert_called_once()
    provider_explanations = build_lessons.call_args.kwargs[
        "provider_explanations"
    ]
    assert provider_explanations == {
        "M001": "Mapped game-level explanation.",
    }


def test_active_review_accepts_sqlite_row():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        "CREATE TABLE games "
        "(id INTEGER, white_player TEXT, black_player TEXT)"
    )
    connection.execute(
        "INSERT INTO games VALUES (?, ?, ?)",
        (5, "Alice", "Opponent"),
    )
    selected_game = connection.execute(
        "SELECT * FROM games WHERE id = 5"
    ).fetchone()

    fake_st = MagicMock()
    fake_st.session_state = {}
    fake_st.button.return_value = False
    fake_st.columns.side_effect = lambda specification, *args, **kwargs: [
        MagicMock()
        for _ in range(
            specification
            if isinstance(specification, int)
            else len(specification)
        )
    ]
    moves = [{
        "ply_index": 1,
        "move_number": 1,
        "color": "White",
        "san": "e4",
        "fen": chess.Board().fen(),
        "lesson": None,
    }]

    with (
        patch("ui.game_review.st", fake_st),
        patch("ui.game_review._render_board", return_value="<svg></svg>"),
        patch("ui.game_review._REVIEW_BOARD_COMPONENT", return_value=None),
    ):
        _show_active_review(
            selected_game,
            [],
            moves,
            "White",
        )

    assert fake_st.markdown.called


def test_active_review_displays_explanation_source():
    fake_st = MagicMock()
    fake_st.session_state = {}
    fake_st.button.return_value = False
    fake_st.columns.side_effect = lambda specification, *args, **kwargs: [
        MagicMock()
        for _ in range(
            specification
            if isinstance(specification, int)
            else len(specification)
        )
    ]
    lesson = {
        "classification": "Mistake",
        "score_after": {"type": "cp", "value": -20},
        "explanation": "A verified coaching explanation.",
        "explanation_source": "groq",
        "played_move": "e4",
        "recommended_move": "Nf3",
    }
    moves = [{
        "ply_index": 1,
        "move_number": 1,
        "color": "White",
        "san": "e4",
        "fen": chess.Board().fen(),
        "lesson": lesson,
    }]

    with (
        patch("ui.game_review.st", fake_st),
        patch("ui.game_review._render_board", return_value="<svg></svg>"),
        patch("ui.game_review._REVIEW_BOARD_COMPONENT", return_value=None),
        patch("ui.game_review._render_eval_graph"),
    ):
        _show_active_review(
            {
                "id": 5,
                "white_player": "Alice",
                "black_player": "Opponent",
            },
            [lesson],
            moves,
            "White",
        )

    fake_st.caption.assert_any_call("Explanation: Groq")


def test_review_classification_labels_are_exact():
    assert _classification_label("Brilliant") == "Brilliant"
    assert _classification_label("Great") == "Great"
    assert _classification_label("Best") == "Best"
    assert _classification_label("Excellent") == "Excellent"
    assert _classification_label("Good") == "Good"
    assert _classification_label("Inaccuracy") == "Inaccuracy"
    assert _classification_label("Mistake") == "Mistake"
    assert _classification_label("Blunder") == "Blunder"
    assert _classification_label("Book") == "Book"
    assert _classification_label("Miss") == "Miss"


@pytest.mark.parametrize("classification", ["Best", "Excellent", "Good"])
def test_render_board_without_coaching_recommendation(classification):
    move = {
        "fen": chess.Board().fen(),
        "from_square": "e2",
        "to_square": "e4",
        "lesson": {
            "classification": classification,
        },
    }

    board_svg = _render_board(move)

    assert "arrow" not in board_svg


def test_render_board_uses_bidirectional_component_keyboard_protocol():
    move = {
        "fen": chess.Board().fen(),
        "fen_after": chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1").fen(),
        "from_square": "e2",
        "to_square": "e4",
        "lesson": None,
    }
    board_svg = _render_board(move, total_moves=12, current_index=3)

    assert "ArrowLeft" not in board_svg
    assert hasattr(game_review_module, "_REVIEW_BOARD_COMPONENT")


def test_review_board_component_updates_streamlit_session_state():
    fake_st = MagicMock()
    fake_st.session_state = {"review_board": {"ply": 4}}

    with patch("ui.game_review.st", fake_st):
        _handle_review_board_ply_change()

    assert fake_st.session_state["review_move_index"] == 4
