from unittest.mock import MagicMock, patch

import chess
from chess.engine import Cp, PovScore

from core.explainer import explain_move
from core.engine import get_principal_variations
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
    explainer = MagicMock(
        return_value=("Rule-based explanation.", "offline")
    )

    with (
        patch.dict("os.environ", {"CHESSMENTOR_LLM_ENABLED": "true"}),
        patch("core.lesson.get_candidate_moves", return_value=candidates),
        patch("core.lesson.select_coaching_move", return_value=recommendation),
        patch(
            "core.lesson.get_principal_variations",
            return_value={"e4": ["e4", "e5"], "Nf3": ["Nf3", "Nc6"]},
        ),
        patch("core.lesson.explain_move_with_source", explainer),
    ):
        lesson = generate_lesson(
            board,
            target_rating=1200,
            depth=18,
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
    assert context["side_to_move"] == "White"
    assert context["evaluation_perspective"] == "White"
    assert context["evaluation_sign_meaning"]["negative_cp"] == "advantage for Black"
    assert context["recommended_is_engine_best"] is False
    assert context["principal_variations"]["played_move"] == {
        "source": "Stockfish",
        "moves": ["e4", "e5"],
    }
    assert context["principal_variations"]["recommended_move"] == {
        "source": "Stockfish",
        "moves": ["Nf3", "Nc6"],
    }
    assert "not a position evaluation" in context["target_rating_semantics"]
    assert context["target_rating"] == 1200
    assert context["move_features"]["played_move"]["moving_piece"] == "P"
    assert context["move_features"]["played_move"]["from_square"] == "e2"
    assert context["move_features"]["played_move"]["to_square"] == "e4"
    assert context["move_features"]["played_move"]["is_capture"] is False
    assert context["move_features"]["played_move"]["gives_check"] is False
    assert context["candidate_move_features"]["e4"]["moving_piece"] == "P"
    assert context["move_features"]["recommended_move"]["moving_piece"] == "N"
    assert context["move_features"]["engine_best_move"]["moving_piece"] == "P"
    assert lesson["explanation"] == "Rule-based explanation."
    assert lesson["explanation_source"] == "offline"
    assert lesson["candidates"] == candidates
    assert board.fen() == chess.Board().fen()


def test_generate_lesson_labels_black_to_move_as_evaluation_perspective():
    board = chess.Board()
    board.push_san("e4")
    candidates = [
        {
            "move": "e5",
            "evaluation": 0.1,
            "score": {"type": "cp", "value": 10},
        },
    ]
    recommendation = {
        "recommended_move": "e5",
        "engine_best_move": "e5",
        "teaching_reasons": [],
    }
    explainer = MagicMock(return_value=("Lesson.", "offline"))

    with (
        patch("core.lesson.get_candidate_moves", return_value=candidates),
        patch("core.lesson.select_coaching_move", return_value=recommendation),
        patch("core.lesson.get_principal_variations", return_value={}),
        patch("core.lesson.explain_move_with_source", explainer),
    ):
        generate_lesson(board, target_rating=451, played_move="e5")

    context = explainer.call_args.kwargs["context"]
    assert context["side_to_move"] == "Black"
    assert context["evaluation_perspective"] == "Black"
    assert context["evaluation_sign_meaning"]["positive_cp"] == "advantage for Black"
    assert context["evaluation_sign_meaning"]["negative_mate"] == (
        "forced mate against Black"
    )
    assert context["recommended_is_engine_best"] is True
    assert context["principal_variations"]["played_move"] is None


def test_game_coach_forwards_played_move_and_structured_evaluations():
    engine = MagicMock()
    engine.analyse.side_effect = [
        {
            "score": PovScore(Cp(100), chess.WHITE),
            "pv": [chess.Move.from_uci("g1f3")],
        },
        {"score": PovScore(Cp(20), chess.WHITE)},
        {"score": PovScore(Cp(100), chess.WHITE)},
    ]
    engine_context = MagicMock()
    engine_context.__enter__.return_value = engine
    lesson_generator = MagicMock(return_value={
        "recommended_move": "Nf3",
        "engine_best_move": "e4",
        "explanation": "Rule-based explanation.",
        "explanation_source": "offline",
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
    assert results[0]["explanation_source"] == "offline"


def test_rule_based_explainer_keeps_legacy_call_and_output():
    explanation = explain_move(chess.Board(), "Nf3", "e4")

    assert "developing your knight" in explanation
    assert "Stockfish's strongest candidate is e4" in explanation


def test_principal_variations_are_stockfish_lines_in_san():
    board = chess.Board()
    first = board.parse_san("e4")
    second = chess.Move.from_uci("e7e5")
    engine = MagicMock()
    engine.analyse.return_value = [{"pv": [first, second]}]
    engine_context = MagicMock()
    engine_context.__enter__.return_value = engine

    with patch(
        "core.engine.chess.engine.SimpleEngine.popen_uci",
        return_value=engine_context,
    ):
        variations = get_principal_variations(
            board.fen(),
            ["e4"],
            depth=8,
        )

    assert variations == {"e4": ["e4", "e5"]}
    assert engine.analyse.call_args.kwargs["root_moves"] == [first]


def test_principal_variation_is_omitted_when_stockfish_returns_no_pv():
    engine = MagicMock()
    engine.analyse.return_value = {"score": None}
    engine_context = MagicMock()
    engine_context.__enter__.return_value = engine

    with patch(
        "core.engine.chess.engine.SimpleEngine.popen_uci",
        return_value=engine_context,
    ):
        variations = get_principal_variations(
            chess.Board().fen(),
            ["e4"],
            depth=8,
        )

    assert variations == {}
