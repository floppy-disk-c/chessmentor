from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import chess
import pytest

from database import db
from ui.game_review import (
    _classification_label,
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
    assert moves[2]["lesson"] is lesson
    assert moves[3]["lesson"] is None


def test_review_moves_rejects_invalid_pgn():
    try:
        _review_moves("", [])
    except ValueError as error:
        assert "Could not read" in str(error)
    else:
        raise AssertionError("Invalid PGN should be rejected.")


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
        patch("ui.game_review._render_board"),
        patch("ui.game_review._render_eval_graph"),
    ):
        _show_active_review(
            {
                "id": 5,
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

    with patch("ui.game_review.components.html") as render_html:
        _render_board(move)

    assert render_html.called
    assert "arrow" not in render_html.call_args.args[0]
