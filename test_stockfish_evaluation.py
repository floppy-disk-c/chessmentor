from unittest.mock import MagicMock, patch

import chess
from chess.engine import Cp, Mate, PovScore

from core.evaluation import compare_evaluations
from core.coach import select_coaching_move
from core.game_coach import coach_game


def test_white_centipawn_loss_uses_white_perspective():
    result = compare_evaluations(
        PovScore(Cp(220), chess.WHITE),
        PovScore(Cp(80), chess.WHITE),
        chess.WHITE,
    )

    assert result["centipawn_loss"] == 140
    assert result["classification"] == "Mistake"


def test_black_centipawn_loss_uses_black_perspective():
    result = compare_evaluations(
        PovScore(Cp(-220), chess.WHITE),
        PovScore(Cp(-90), chess.WHITE),
        chess.BLACK,
    )

    assert result["centipawn_loss"] == 130
    assert result["classification"] == "Mistake"


def test_forced_mate_appearing_after_move_is_not_centipawn_loss():
    result = compare_evaluations(
        PovScore(Cp(25), chess.WHITE),
        PovScore(Mate(3), chess.WHITE),
        chess.WHITE,
    )

    assert result["centipawn_loss"] is None
    assert result["classification"] == "Forced mate for player"
    assert result["score_after"] == {"type": "mate", "value": 3}


def test_lost_forced_mate_is_not_centipawn_loss():
    result = compare_evaluations(
        PovScore(Mate(4), chess.WHITE),
        PovScore(Cp(150), chess.WHITE),
        chess.WHITE,
    )

    assert result["centipawn_loss"] is None
    assert result["classification"] == "Forced mate opportunity lost"
    assert result["score_before"] == {"type": "mate", "value": 4}


def test_forced_mate_against_player_is_not_centipawn_loss():
    result = compare_evaluations(
        PovScore(Cp(20), chess.WHITE),
        PovScore(Mate(-2), chess.WHITE),
        chess.WHITE,
    )

    assert result["centipawn_loss"] is None
    assert result["classification"] == "Forced mate against player"
    assert result["score_after"] == {"type": "mate", "value": -2}


def test_two_ordinary_evaluations_report_centipawn_loss():
    result = compare_evaluations(
        PovScore(Cp(90), chess.WHITE),
        PovScore(Cp(45), chess.WHITE),
        chess.WHITE,
    )

    assert result["score_before"] == {"type": "cp", "value": 90}
    assert result["score_after"] == {"type": "cp", "value": 45}
    assert result["centipawn_loss"] == 45
    assert result["classification"] == "Good"


def test_coach_selector_keeps_forced_mate_as_a_separate_score():
    candidates = [
        {
            "move": "d4",
            "evaluation": 4.5,
            "score": {"type": "cp", "value": 450},
        },
        {
            "move": "e4",
            "evaluation": None,
            "score": {"type": "mate", "value": 3},
        },
    ]

    result = select_coaching_move(chess.Board(), candidates, target_rating=900)

    assert result["engine_best_move"] == "e4"
    assert result["recommended_move"] == "e4"
    assert result["engine_evaluation"] is None
    assert result["engine_score"] == {"type": "mate", "value": 3}


def test_coach_keeps_position_before_move_and_separate_recommendations():
    engine = MagicMock()
    engine.analyse.side_effect = [
        {"score": PovScore(Cp(100), chess.WHITE)},
        {"score": PovScore(Cp(20), chess.WHITE)},
    ]
    engine_context = MagicMock()
    engine_context.__enter__.return_value = engine
    lesson = {
        "recommended_move": "d4",
        "engine_best_move": "Nf3",
        "explanation": "A teaching alternative.",
    }
    pgn = '[Event "Test"]\n[Result "*"]\n\n1. e4 *'

    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=engine_context,
        ),
        patch("core.game_coach.generate_lesson", return_value=lesson),
    ):
        results = coach_game(pgn, target_rating=900, player_color="White")

    assert len(results) == 1
    assert results[0]["fen"] == chess.Board().fen()
    assert results[0]["played_move"] == "e4"
    assert results[0]["recommended_move"] == "d4"
    assert results[0]["engine_best_move"] == "Nf3"


def test_coach_reports_lost_mate_without_centipawn_loss():
    engine = MagicMock()
    engine.analyse.side_effect = [
        {"score": PovScore(Mate(3), chess.WHITE)},
        {"score": PovScore(Cp(100), chess.WHITE)},
    ]
    engine_context = MagicMock()
    engine_context.__enter__.return_value = engine
    lesson = {
        "recommended_move": "d4",
        "engine_best_move": "Nf3",
        "explanation": "A teaching alternative.",
    }

    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=engine_context,
        ),
        patch("core.game_coach.generate_lesson", return_value=lesson),
    ):
        results = coach_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 *',
            target_rating=900,
            player_color="White",
        )

    assert len(results) == 1
    assert results[0]["classification"] == "Forced mate opportunity lost"
    assert results[0]["centipawn_loss"] is None
    assert results[0]["score_before"] == {"type": "mate", "value": 3}
    assert results[0]["recommended_move"] == "d4"
    assert results[0]["engine_best_move"] == "Nf3"
