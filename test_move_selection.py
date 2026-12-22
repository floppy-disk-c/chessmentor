from unittest.mock import MagicMock, patch

import chess

from core.game_coach import coach_game
from core.lesson import generate_lesson
from core.move_selection import select_move_for_explanation


def test_selection_policy_for_move_classifications():
    cases = (
        ("Brilliant", True, "Move classified as Brilliant"),
        ("Inaccuracy", True, "Move classified as Inaccuracy"),
        ("Mistake", True, "Move classified as Mistake"),
        ("Blunder", True, "Move classified as Blunder"),
        ("Best", False, None),
        ("Excellent", False, None),
        ("Good", False, None),
    )
    for classification, should_explain, reason in cases:
        selection = select_move_for_explanation(classification)

        assert selection["should_explain"] is should_explain
        assert selection["selection_reasons"] == ([reason] if reason else [])
        assert selection["selection_priority"] == (
            100 if should_explain else 0
        )


def test_verified_objective_signal_can_select_positive_move():
    selection = select_move_for_explanation(
        "Excellent",
        objective_signals=[
            {
                "verified": True,
                "reason": "Verified tactical resource",
                "priority": 60,
            },
            {
                "verified": False,
                "reason": "Unverified idea",
                "priority": 90,
            },
        ],
    )

    assert selection == {
        "should_explain": True,
        "selection_reasons": ["Verified tactical resource"],
        "selection_priority": 60,
    }


def _coach_one_classified_move(classification):
    analysis = _mock_analysis(classification)
    lesson = {
        "recommended_move": "Nf3",
        "explanation": "Detailed lesson.",
        "principal_variations": {
            "played_move": {
                "source": "Stockfish",
                "moves": ["e4", "e5"],
            },
            "recommended_move": {
                "source": "Stockfish",
                "moves": ["Nf3", "Nc6"],
            },
            "engine_best_move": {
                "source": "Stockfish",
                "moves": ["Nf3", "Nc6"],
            },
        },
    }

    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=_engine_context(),
        ),
        patch("core.game_coach._result_for_move", return_value=analysis),
        patch("core.game_coach.generate_lesson", return_value=lesson) as generate,
    ):
        results = coach_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 *',
            target_rating=900,
        )

    return results, generate


def test_coach_generates_lessons_for_mandatory_classifications():
    for classification in ("Brilliant", "Inaccuracy", "Mistake", "Blunder"):
        results, generate = _coach_one_classified_move(classification)

        generate.assert_called_once()
        assert len(results) == 1
        move_result = results[0]
        assert move_result["classification"] == classification
        assert move_result["should_explain"] is True
        assert move_result["selection_reasons"] == [
            f"Move classified as {classification}"
        ]
        assert move_result["selection_priority"] == 100
        assert move_result["fen"] == chess.Board().fen()
        assert move_result["played_move"] == "e4"
        assert move_result["engine_best_move"] == "Nf3"
        assert move_result["recommended_move"] == "Nf3"
        assert move_result["score_before"] == {"type": "cp", "value": 100}
        assert move_result["score_after"] == {"type": "cp", "value": 20}
        assert move_result["score_after_best"] == {
            "type": "cp",
            "value": 100,
        }
        assert move_result["centipawn_loss"] == 80
        assert move_result["brilliant_evidence"]["verified"] is (
            classification == "Brilliant"
        )
        assert move_result["principal_variations"] == {
            "played_move": {
                "source": "Stockfish",
                "moves": ["e4", "e5"],
            },
            "recommended_move": {
                "source": "Stockfish",
                "moves": ["Nf3", "Nc6"],
            },
            "engine_best_move": {
                "source": "Stockfish",
                "moves": ["Nf3", "Nc6"],
            },
        }
        assert generate.call_args.kwargs["evaluation_after_best"] == {
            "type": "cp",
            "value": 100,
        }
        assert generate.call_args.kwargs["classification"] == classification
        assert generate.call_args.kwargs["win_probability_loss"] == 0.08
        assert generate.call_args.kwargs["brilliant_evidence"]["verified"] is (
            classification == "Brilliant"
        )


def _engine_context():
    context = MagicMock()
    context.__enter__.return_value = MagicMock()
    return context


def _mock_analysis(classification):
    brilliant_evidence = {
        "verified": classification == "Brilliant",
        "reasons": ["verified test evidence"]
        if classification == "Brilliant"
        else [],
    }
    classification_result = {
        "classification": classification,
        "centipawn_loss": 80,
        "mate_loss": None,
        "brilliant_evidence": brilliant_evidence,
        "best_win_probability": 0.6,
        "played_win_probability": 0.52,
        "win_probability_loss": 0.08,
    }
    best_move = chess.Move.from_uci("g1f3")
    played_move = chess.Move.from_uci("e2e4")
    return {
        "score_before": {"type": "cp", "value": 100},
        "score_after": {"type": "cp", "value": 20},
        "score_after_best": {"type": "cp", "value": 100},
        "second_best_score": {"type": "cp", "value": 80},
        "best_move": best_move,
        "best_move_san": "Nf3",
        "played_move_san": "e4",
        "classification": classification_result,
        "candidate_moves": [],
        "best_result": {"pv": [best_move, chess.Move.from_uci("b8c6")]},
        "played_result": {
            "pv": [played_move, chess.Move.from_uci("e7e5")]
        },
    }


def test_complete_analysis_keeps_classification_for_each_player_move():
    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=_engine_context(),
        ),
        patch(
            "core.game_coach._result_for_move",
            side_effect=[
                _mock_analysis("Best"),
                _mock_analysis("Good"),
            ],
        ),
        patch("core.game_coach.generate_lesson") as generate,
    ):
        results = coach_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 *',
            target_rating=900,
            player_color="White",
            include_all_moves=True,
        )

    assert [result["played_move"] for result in results] == ["e4", "Nf3"]
    assert [result["classification"] for result in results] == ["Best", "Good"]
    assert all(result["should_explain"] is False for result in results)
    assert all(result["selection_reasons"] == [] for result in results)
    assert generate.call_count == 0


def test_opponent_moves_never_receive_lessons():
    with (
        patch(
            "core.game_coach.chess.engine.SimpleEngine.popen_uci",
            return_value=_engine_context(),
        ),
        patch(
            "core.game_coach._result_for_move",
            return_value=_mock_analysis("Mistake"),
        ),
        patch(
            "core.game_coach.generate_lesson",
            return_value={
                "recommended_move": "Nc6",
                "explanation": "Detailed lesson.",
            },
        ) as generate,
    ):
        results = coach_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 e5 *',
            target_rating=900,
            player_color="Black",
        )

    generate.assert_called_once()
    assert len(results) == 1
    assert results[0]["player"] == "Black"
    assert results[0]["played_move"] == "e5"


def test_missing_principal_variations_remain_missing_in_lesson_context():
    board = chess.Board()
    recommendation = {
        "recommended_move": "Nf3",
        "engine_best_move": "e4",
        "teaching_reasons": [],
    }
    explainer = MagicMock(return_value=("Lesson.", "offline"))

    with (
        patch("core.lesson.select_coaching_move", return_value=recommendation),
        patch("core.lesson.is_llm_enabled", return_value=False),
        patch("core.lesson.get_principal_variations") as get_variations,
        patch("core.lesson.explain_move_with_source", explainer),
    ):
        lesson = generate_lesson(
            board,
            target_rating=900,
            candidates=[
                {
                    "move": "e4",
                    "evaluation": 0.1,
                    "score": {"type": "cp", "value": 10},
                },
            ],
            principal_variations={},
        )

    get_variations.assert_not_called()
    context = explainer.call_args.kwargs["context"]
    assert context["principal_variations"] == {
        "played_move": None,
        "recommended_move": None,
        "engine_best_move": None,
    }
    assert lesson["principal_variations"] == context["principal_variations"]
