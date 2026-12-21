from unittest.mock import MagicMock, patch

import chess
from chess.engine import Cp, Mate, PovScore

from core.evaluation import compare_evaluations
from core.coach import select_coaching_move
from core.game_coach import coach_game


def _engine_context(engine):
    context = MagicMock()
    context.__enter__.return_value = engine
    return context


def test_compare_evaluations_uses_white_win_probability():
    result = compare_evaluations(
        PovScore(Cp(220), chess.WHITE),
        PovScore(Cp(80), chess.WHITE),
        chess.WHITE,
    )

    assert result["centipawn_loss"] == 140
    assert result["win_probability_loss"] > 0.10
    assert result["classification"] == "Mistake"


def test_compare_evaluations_uses_black_win_probability():
    result = compare_evaluations(
        PovScore(Cp(-220), chess.WHITE),
        PovScore(Cp(-90), chess.WHITE),
        chess.BLACK,
    )

    assert result["centipawn_loss"] == 130
    assert result["win_probability_loss"] > 0.10
    assert result["classification"] == "Mistake"


def test_mate_scores_use_win_probability_and_keep_type():
    result = compare_evaluations(
        PovScore(Cp(25), chess.WHITE),
        PovScore(Mate(3), chess.WHITE),
        chess.WHITE,
    )

    assert result["centipawn_loss"] is None
    assert result["win_probability_loss"] == 0
    assert result["classification"] == "Excellent"
    assert result["score_after"] == {"type": "mate", "value": 3}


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


def test_coach_scores_the_played_move_from_the_same_root_position():
    engine = MagicMock()
    engine.analyse.side_effect = [
        [
            {
                "score": PovScore(Cp(100), chess.WHITE),
                "pv": [chess.Move.from_uci("g1f3")],
            },
            {
                "score": PovScore(Cp(80), chess.WHITE),
                "pv": [chess.Move.from_uci("d2d4")],
            },
        ],
        {"score": PovScore(Cp(20), chess.WHITE)},
    ]
    lesson = {
        "recommended_move": "d4",
        "engine_best_move": "Nf3",
        "explanation": "A teaching alternative.",
    }

    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=_engine_context(engine),
        ),
        patch("core.game_coach.generate_lesson", return_value=lesson),
    ):
        results = coach_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 *',
            target_rating=900,
            player_color="White",
        )

    root_fen = chess.Board().fen()
    assert len(results) == 1
    assert results[0]["fen"] == root_fen
    assert results[0]["played_move"] == "e4"
    assert results[0]["engine_best_move"] == "Nf3"
    assert results[0]["recommended_move"] == "d4"
    assert results[0]["classification"] == "Inaccuracy"
    assert engine.analyse.call_args_list[0].args[0].fen() == root_fen
    assert engine.analyse.call_args_list[1].args[0].fen() == root_fen
    assert engine.analyse.call_args_list[0].kwargs == {"multipv": 2}
    assert engine.analyse.call_args_list[1].kwargs == {
        "root_moves": [chess.Move.from_uci("e2e4")]
    }


def test_coach_classifies_losing_a_mate_using_probability_loss():
    engine = MagicMock()
    engine.analyse.side_effect = [
        [
            {
                "score": PovScore(Mate(3), chess.WHITE),
                "pv": [chess.Move.from_uci("d2d4")],
            },
            {
                "score": PovScore(Cp(300), chess.WHITE),
                "pv": [chess.Move.from_uci("c2c4")],
            },
        ],
        {"score": PovScore(Cp(100), chess.WHITE)},
    ]
    lesson = {
        "recommended_move": "d4",
        "engine_best_move": "Nf3",
        "explanation": "A teaching alternative.",
    }

    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=_engine_context(engine),
        ),
        patch("core.game_coach.generate_lesson", return_value=lesson),
    ):
        results = coach_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 *',
            target_rating=900,
            player_color="White",
        )

    assert len(results) == 1
    assert results[0]["classification"] == "Blunder"
    assert results[0]["centipawn_loss"] is None
    assert results[0]["win_probability_loss"] > 0.20


def test_coach_include_all_moves_filters_black_and_returns_one_per_move():
    engine = MagicMock()
    engine.analyse.return_value = [
        {
            "score": PovScore(Cp(-20), chess.WHITE),
            "pv": [chess.Move.from_uci("e7e5")],
        },
        {
            "score": PovScore(Cp(-40), chess.WHITE),
            "pv": [chess.Move.from_uci("c7c5")],
        },
    ]
    pgn = '[Event "Test"]\n[Result "*"]\n\n1. e4 e5 *'

    with patch(
        "core.game_coach.chess.engine.SimpleEngine.popen_uci",
        return_value=_engine_context(engine),
    ):
        results = coach_game(
            pgn,
            target_rating=900,
            player_color="Black",
            include_all_moves=True,
        )

    assert len(results) == 1
    assert results[0]["played_move"] == "e5"
    assert results[0]["player"] == "Black"
    assert results[0]["score_before"]["value"] == 20
    assert results[0]["score_after"]["value"] == 20
