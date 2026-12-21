import chess
import pytest
from unittest.mock import patch

from ui.game_review import (
    _classification_label,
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


def test_review_classification_labels_are_exact():
    assert _classification_label("Brilliant") == "Brilliant"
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
