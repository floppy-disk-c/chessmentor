import math

import chess
import pytest
from chess.engine import Cp, Mate, PovScore

from core.evaluation import (
    classify_move_outcome,
    classify_probability_loss,
    describe_score,
    win_probability,
)
from core.move_features import has_brilliant_criteria


@pytest.mark.parametrize(
    ("loss", "label"),
    [
        (0.02, "Excellent"),
        (0.020001, "Good"),
        (0.05, "Good"),
        (0.050001, "Inaccuracy"),
        (0.10, "Inaccuracy"),
        (0.100001, "Mistake"),
        (0.20, "Mistake"),
        (0.200001, "Blunder"),
    ],
)
def test_probability_loss_thresholds(loss, label):
    assert classify_probability_loss(loss) == label


def test_score_conversion_uses_the_mover_perspective_for_both_colors():
    white_score = PovScore(Cp(100), chess.WHITE)
    black_advantage_as_white = PovScore(Cp(100), chess.WHITE)

    assert describe_score(white_score, chess.WHITE) == {
        "type": "cp",
        "value": 100,
    }
    assert describe_score(black_advantage_as_white, chess.BLACK) == {
        "type": "cp",
        "value": -100,
    }
    assert win_probability(describe_score(white_score, chess.WHITE)) == pytest.approx(
        1 / (1 + math.exp(-0.00368208 * 100))
    )
    assert win_probability(describe_score(black_advantage_as_white, chess.BLACK)) < 0.5


@pytest.mark.parametrize(
    ("score", "probability"),
    [
        ({"type": "mate", "value": 3}, 1.0),
        ({"type": "mate", "value": -3}, 0.0),
    ],
)
def test_mate_scores_map_to_win_and_loss(score, probability):
    assert win_probability(score) == probability


@pytest.mark.parametrize(
    ("played", "expected"),
    [
        ({"type": "cp", "value": 0}, 0.5),
        ({"type": "mate", "value": 4}, 1.0),
        ({"type": "mate", "value": -4}, 0.0),
    ],
)
def test_classification_reports_win_probability_loss(played, expected):
    result = classify_move_outcome(
        {"type": "cp", "value": 0},
        played,
        {"type": "cp", "value": 0},
        played_move="e4",
        best_move="Nf3",
    )

    assert result["played_win_probability"] == expected
    assert result["win_probability_loss"] == max(0.0, 0.5 - expected)


def test_best_move_can_be_great_when_it_wins_a_substantial_alternative_gap():
    result = classify_move_outcome(
        {"type": "cp", "value": 0},
        {"type": "cp", "value": 400},
        {"type": "cp", "value": 400},
        played_move="Qh5",
        best_move="Qh5",
        second_best_score={"type": "cp", "value": 0},
    )

    assert result["classification"] == "Great"


def test_great_does_not_apply_to_only_move_or_obvious_recapture():
    scores = {
        "score_before": {"type": "cp", "value": 0},
        "score_played": {"type": "cp", "value": 400},
        "score_best": {"type": "cp", "value": 400},
        "played_move": "Rxd5",
        "best_move": "Rxd5",
        "second_best_score": {"type": "cp", "value": 0},
    }
    assert classify_move_outcome(
        **scores,
        is_only_legal_move=True,
    )["classification"] == "Best"
    assert classify_move_outcome(
        **scores,
        is_obvious_recapture=True,
    )["classification"] == "Best"


def test_book_overrides_other_labels():
    result = classify_move_outcome(
        {"type": "cp", "value": 0},
        {"type": "cp", "value": -500},
        {"type": "cp", "value": 0},
        played_move="a blunder",
        best_move="best",
        is_book=True,
    )

    assert result["classification"] == "Book"


def test_brilliant_requires_second_best_to_be_below_complete_win():
    result = classify_move_outcome(
        {"type": "cp", "value": 800},
        {"type": "cp", "value": 800},
        {"type": "cp", "value": 800},
        played_move="Ra6",
        best_move="Nf3",
        second_best_score={"type": "cp", "value": 800},
        brilliant_evidence={"verified": True},
    )

    assert result["classification"] == "Best"


def test_real_piece_sacrifice_is_brilliant_after_exchange_verification():
    board = chess.Board("7k/1p6/8/8/8/8/8/R3K3 w - - 0 1")
    sacrifice = board.parse_san("Ra6")
    evidence = has_brilliant_criteria(
        board,
        sacrifice,
        win_probability_loss=0.0,
        played_win_probability=0.5,
        second_best_win_probability=0.5,
    )

    result = classify_move_outcome(
        {"type": "cp", "value": 0},
        {"type": "cp", "value": 0},
        {"type": "cp", "value": 0},
        played_move="Ra6",
        best_move="Nf3",
        second_best_score={"type": "cp", "value": 0},
        brilliant_evidence=evidence,
    )

    assert evidence["verified"] is True
    assert evidence["net_material_loss"] == 5
    assert result["classification"] == "Brilliant"


def test_equal_rook_trade_does_not_qualify_as_brilliant():
    board = chess.Board("3r4/7k/8/8/3R4/8/8/3RK3 w - - 0 1")
    move = board.parse_san("Kf1")
    evidence = has_brilliant_criteria(
        board,
        move,
        win_probability_loss=0.0,
        played_win_probability=0.5,
        second_best_win_probability=0.5,
    )

    result = classify_move_outcome(
        {"type": "cp", "value": 0},
        {"type": "cp", "value": 0},
        {"type": "cp", "value": 0},
        played_move="Kf1",
        best_move="Nf3",
        second_best_score={"type": "cp", "value": 0},
        brilliant_evidence=evidence,
    )

    assert evidence["verified"] is False
    assert result["classification"] != "Brilliant"


def test_equal_piece_capture_and_recapture_is_not_brilliant():
    board = chess.Board("7k/1p6/2n5/1B6/8/8/8/4K3 w - - 0 1")
    move = board.parse_san("Bxc6")
    evidence = has_brilliant_criteria(
        board,
        move,
        win_probability_loss=0.0,
        played_win_probability=0.5,
        second_best_win_probability=0.5,
    )

    assert evidence["verified"] is False
    assert evidence["net_material_loss"] is None


def test_previously_attacked_piece_can_still_verify_a_deliberate_sacrifice():
    board = chess.Board("7k/8/8/8/8/8/1p6/R3K3 w - - 0 1")
    move = board.parse_san("Kf1")

    evidence = has_brilliant_criteria(
        board,
        move,
        win_probability_loss=0.0,
        played_win_probability=0.5,
        second_best_win_probability=0.5,
    )

    assert evidence["verified"] is True
    assert evidence["net_material_loss"] == 13


def test_forced_check_evasion_cannot_be_brilliant():
    board = chess.Board("3rq3/4q2q/8/3K4/8/8/8/5k2 w - - 0 1")
    move = board.parse_san("Kc4")
    evidence = has_brilliant_criteria(
        board,
        move,
        win_probability_loss=0.0,
        played_win_probability=0.5,
        second_best_win_probability=0.5,
    )

    assert evidence["forced_check_evasion"] is True
    assert evidence["verified"] is False


def test_mate_score_types_are_preserved_by_python_chess_conversion():
    assert describe_score(PovScore(Mate(2), chess.WHITE), chess.WHITE) == {
        "type": "mate",
        "value": 2,
    }
    assert describe_score(PovScore(Mate(2), chess.WHITE), chess.BLACK) == {
        "type": "mate",
        "value": -2,
    }
