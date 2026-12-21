import chess
import pytest

from core.move_features import evaluate_move_features


def test_capture_features_include_en_passant_and_restore_board():
    board = chess.Board(
        "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3"
    )
    move = board.parse_san("exd6")
    original_fen = board.fen()

    features = evaluate_move_features(board, move)

    assert features["is_capture"] is True
    assert features["captured_piece"] == "p"
    assert features["moving_piece"] == "P"
    assert features["material_change"] == 1
    assert board.fen() == original_fen


def test_move_features_reject_illegal_moves():
    with pytest.raises(ValueError, match="Illegal move"):
        evaluate_move_features(chess.Board(), chess.Move.from_uci("e2e5"))
