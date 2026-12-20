from unittest.mock import MagicMock, patch

import chess
from chess.engine import Cp, PovScore

from core.explainer import explain_move
from core.game_coach import coach_game
from core.lesson import generate_lesson


def test_generate_lesson_passes_full_context_to_explainer():
    board = chess.Board()
    candidates = [
        {
            "move": "e4",
            "evaluation": 0.25,
            "score": {"type": "cp", "value": 25},
        },
        {
            "move": "Nf3",
            "evaluation": None,
            "score": {"type": "mate", "value": 3},
        },
    ]
    recommendation = {
        "recommended_move": "Nf3",
        "engine_best_move": "e4",
        "engine_evaluation": 0.25,
        "recommended_evaluation": None,
        "engine_score": {"type": "cp", "value": 25},
        "recommended_score": {"type": "mate", "value": 3},
        "target_rating": 1200,
        "teaching_reasons": ["Develops a minor piece"],
    }
    evaluation_before = {"type": "cp", "value": 50}
    evaluation_after = {"type": "mate", "value": -2}
    explainer = MagicMock(return_value="Rule-based explanation.")

    with (
        patch("core.lesson.get_candidate_moves", return_value=candidates),
        patch("core.lesson.select_coaching_move", return_value=recommendation),
        patch("core.lesson.explain_move", explainer),
    ):
        lesson = generate_lesson(
            board,
            target_rating=1200,
            depth=9,
            played_move="e4",
            evaluation_before=evaluation_before,
            evaluation_after=evaluation_after,
        )

    context = explainer.call_args.kwargs["context"]
    assert context["fen"] == chess.Board().fen()
    assert context["played_move"] == "e4"
    assert context["recommended_move"] == "Nf3"
    assert context["engine_best_move"] == "e4"
    assert context["teaching_reasons"] == ["Develops a minor piece"]
    assert context["candidate_moves"] == candidates
    assert context["evaluation_before"] == evaluation_before
    assert context["evaluation_after"] == evaluation_after
    assert context["target_rating"] == 1200
    assert context["move_features"]["played_move"]["moving_piece"] == "P"
    assert context["move_features"]["recommended_move"]["moving_piece"] == "N"
    assert context["move_features"]["engine_best_move"]["moving_piece"] == "P"
    assert lesson["explanation"] == "Rule-based explanation."
    assert lesson["candidates"] == candidates
    assert board.fen() == chess.Board().fen()


def test_game_coach_forwards_played_move_and_structured_evaluations():
    engine = MagicMock()
    engine.analyse.side_effect = [
        {"score": PovScore(Cp(100), chess.WHITE)},
        {"score": PovScore(Cp(20), chess.WHITE)},
    ]
    engine_context = MagicMock()
    engine_context.__enter__.return_value = engine
    lesson_generator = MagicMock(return_value={
        "recommended_move": "Nf3",
        "engine_best_move": "e4",
        "explanation": "Rule-based explanation.",
    })
    pgn = '[Event "Test"]\n[Result "*"]\n\n1. e4 *'

    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=engine_context,
        ),
        patch("core.game_coach.generate_lesson", lesson_generator),
    ):
        results = coach_game(pgn, target_rating=900, player_color="White")

    lesson_generator.assert_called_once()
    assert lesson_generator.call_args.args[0].fen() == chess.Board().fen()
    assert lesson_generator.call_args.kwargs["played_move"] == "e4"
    assert lesson_generator.call_args.kwargs["evaluation_before"] == {
        "type": "cp",
        "value": 100,
    }
    assert lesson_generator.call_args.kwargs["evaluation_after"] == {
        "type": "cp",
        "value": 20,
    }
    assert results[0]["explanation"] == "Rule-based explanation."


def test_rule_based_explainer_keeps_legacy_call_and_output():
    explanation = explain_move(chess.Board(), "Nf3", "e4")

    assert "developing your knight" in explanation
    assert "Stockfish's strongest candidate is e4" in explanation
