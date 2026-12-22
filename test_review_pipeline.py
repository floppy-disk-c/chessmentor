import chess

from core.game_coach import build_game_lessons
from core.review_packet import build_review_packet
from core.review_response import parse_review_response


def _analysis():
    return {
        "move_id": "M001",
        "ply_index": 1,
        "move_number": 1,
        "player": "White",
        "played_move": "e4",
        "classification": "Mistake",
        "should_explain": True,
        "selection_reasons": ["Move classified as Mistake"],
        "selection_priority": 100,
        "fen": chess.Board().fen(),
        "score_before": {"type": "cp", "value": 20},
        "score_after": {"type": "cp", "value": -20},
        "score_after_best": {"type": "cp", "value": 20},
        "centipawn_loss": 40,
        "win_probability_loss": 0.03,
        "candidate_moves": [
            {
                "move": "e4",
                "evaluation": 0.2,
                "score": {"type": "cp", "value": 20},
            },
            {
                "move": "Nf3",
                "evaluation": 0.1,
                "score": {"type": "cp", "value": 10},
            },
        ],
        "available_principal_variations": {},
        "engine_best_move": "e4",
        "brilliant_evidence": {"verified": False, "reasons": []},
        "mate_loss": None,
    }


def test_game_response_is_mapped_to_lesson_by_move_id(monkeypatch):
    monkeypatch.setattr("core.lesson.is_llm_enabled", lambda: False)
    monkeypatch.setattr(
        "core.explainer.explanation_is_consistent",
        lambda explanation, context: True,
    )

    lessons = build_game_lessons(
        [_analysis()],
        target_rating=1200,
        include_all_moves=True,
        allow_llm=False,
        provider_explanations={
            "M001": "The played move concedes central control.",
            "M002": "This belongs to a different move.",
        },
    )

    assert len(lessons) == 1
    assert lessons[0]["move_id"] == "M001"
    assert lessons[0]["explanation"].startswith(
        "The played move concedes central control."
    )
    assert lessons[0]["explanation_source"] == "groq"


def test_missing_or_unmapped_game_explanation_uses_offline_fallback(monkeypatch):
    monkeypatch.setattr("core.lesson.is_llm_enabled", lambda: False)
    lessons = build_game_lessons(
        [_analysis()],
        target_rating=1200,
        include_all_moves=True,
        allow_llm=False,
        provider_explanations={"M002": "Wrong move."},
    )

    assert lessons[0]["move_id"] == "M001"
    assert lessons[0]["explanation_source"] == "offline"
    assert lessons[0]["explanation"]


def test_missing_or_invalid_game_response_uses_offline_fallback(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr("core.lesson.is_llm_enabled", lambda: False)
    packet = build_review_packet(
        {
            "game_id": "game-123",
            "white_player": "Alice",
            "black_player": "Bob",
            "me": "Alice",
            "my_colour": "White",
            "result": "*",
        },
        '[Event "Review"]\n\n1. e4 e5 *',
        [_analysis()],
        review_id="fallback-test",
    )

    for index, raw_response in enumerate(("not JSON", "")):
        parsed = parse_review_response(
            raw_response,
            packet,
            tmp_path / str(index),
        )
        assert not parsed.valid
        assert parsed.explanations == []

        lessons = build_game_lessons(
            [_analysis()],
            target_rating=1200,
            include_all_moves=True,
            allow_llm=False,
            provider_explanations={
                explanation["move_id"]: explanation["explanation"]
                for explanation in parsed.explanations
            },
        )
        assert lessons[0]["move_id"] == "M001"
        assert lessons[0]["explanation_source"] == "offline"
        assert lessons[0]["explanation"]
