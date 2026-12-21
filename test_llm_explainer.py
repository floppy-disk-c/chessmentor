import logging

import chess
import pytest
import requests

from core.explainer import explain_move
from core.llm_explainer import (
    _build_messages,
    explanation_is_consistent,
    generate_explanation,
)


LESSON_CONTEXT = {
    "fen": chess.Board().fen(),
    "played_move": "d4",
    "recommended_move": "Nf3",
    "engine_best_move": "e4",
    "candidate_moves": [
        {"move": "e4", "evaluation": 0.25, "score": {"type": "cp", "value": 25}},
        {"move": "Nf3", "evaluation": 0.2, "score": {"type": "cp", "value": 20}},
    ],
    "evaluation_before": {"type": "cp", "value": 50},
    "evaluation_after": {"type": "cp", "value": -20},
    "move_features": {
        "played_move": {"moving_piece": "P", "material_change": 0},
        "recommended_move": {
            "moving_piece": "N",
            "material_change": 0,
            "from_square": "g1",
            "to_square": "f3",
        },
        "engine_best_move": {"moving_piece": "P", "material_change": 0},
    },
    "teaching_reasons": ["Develops a minor piece"],
    "target_rating": 1200,
}


class MockResponse:
    def __init__(self, payload=None, json_error=None):
        self.payload = payload
        self.json_error = json_error

    def raise_for_status(self):
        return None

    def json(self):
        if self.json_error:
            raise self.json_error
        return self.payload


def test_generate_explanation_sends_context_and_returns_text(monkeypatch):
    captured = {}
    explanation = "Develop your knight to a useful square."

    def mock_post(url, *, json, timeout):
        captured.update(url=url, request=json, timeout=timeout)
        return MockResponse({"message": {"content": f" {explanation} "}})

    monkeypatch.setattr("core.llm_explainer.requests.post", mock_post)
    monkeypatch.setenv("CHESSMENTOR_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("CHESSMENTOR_LLM_URL", "http://localhost:11434/")
    monkeypatch.setenv("CHESSMENTOR_LLM_MODEL", "qwen2.5:0.5b")
    monkeypatch.setenv("CHESSMENTOR_LLM_TIMEOUT", "90")

    assert generate_explanation(LESSON_CONTEXT) == explanation
    assert captured["url"] == "http://localhost:11434/api/chat"
    assert captured["timeout"] == 90
    assert captured["request"]["model"] == "qwen2.5:0.5b"
    assert captured["request"]["stream"] is False
    prompt = captured["request"]["messages"][1]["content"]
    assert "Develops a minor piece" in prompt
    assert "recommended_move" in prompt


def test_groq_provider_uses_chat_completions_and_environment_key(monkeypatch):
    captured = {}
    api_key = "test-groq-secret"

    def mock_post(url, *, json, headers, timeout):
        captured.update(url=url, request=json, headers=headers, timeout=timeout)
        return MockResponse({
            "choices": [{"message": {"content": "The played move weakens."}}],
        })

    monkeypatch.setattr("core.llm_explainer.requests.post", mock_post)
    monkeypatch.setenv("CHESSMENTOR_LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", api_key)
    monkeypatch.setenv("CHESSMENTOR_GROQ_MODEL", "test-model")

    assert generate_explanation(LESSON_CONTEXT) == (
        "The played move weakens."
    )
    assert captured["url"] == (
        "https://api.groq.com/openai/v1/chat/completions"
    )
    assert captured["headers"]["Authorization"] == f"Bearer {api_key}"
    assert captured["request"]["model"] == "test-model"
    assert captured["request"]["max_completion_tokens"] == 180
    assert api_key not in str(captured["request"])


def test_groq_without_key_or_model_uses_offline_fallback(monkeypatch, caplog):
    def unexpected_request(*args, **kwargs):
        raise AssertionError("Groq should not be called without configuration")

    monkeypatch.setattr("core.llm_explainer.requests.post", unexpected_request)
    monkeypatch.setenv("CHESSMENTOR_LLM_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("CHESSMENTOR_GROQ_MODEL", raising=False)

    with caplog.at_level(logging.WARNING):
        assert generate_explanation(LESSON_CONTEXT) is None

    assert "GROQ_API_KEY" in caplog.text


def test_prompt_includes_verified_lesson_facts():
    context = {
        **LESSON_CONTEXT,
        "evaluation_after_best": {"type": "cp", "value": 40},
        "classification": "Inaccuracy",
        "win_probability_loss": 0.04,
        "mate_loss": False,
        "brilliant_evidence": {"verified": False, "reasons": []},
        "candidate_move_features": {
            "e4": {"moving_piece": "P", "is_capture": False},
        },
        "verified_chess_claims": ["Nf3 attacks the queen"],
    }

    prompt = _build_messages(context)[1]["content"]

    assert '"classification":"Inaccuracy"' in prompt
    assert '"evaluation_after_best":{"type":"cp","value":40}' in prompt
    assert '"is_capture":false' in prompt
    assert '"Nf3 attacks the queen"' in prompt


def test_prompt_explains_perspective_rating_and_identical_moves():
    context = {
        **LESSON_CONTEXT,
        "side_to_move": "Black",
        "evaluation_perspective": "Black",
        "evaluation_sign_meaning": {
            "positive_cp": "advantage for Black",
            "negative_cp": "advantage for White",
            "positive_mate": "forced mate against White",
            "negative_mate": "forced mate against Black",
        },
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "recommended_is_engine_best": True,
        "target_rating_semantics": (
            "The learner's target difficulty; not a position evaluation "
            "or a player identity."
        ),
        "principal_variations": {
            "played_move": None,
            "recommended_move": {
                "source": "Stockfish",
                "moves": ["Kc7", "Kb6"],
            },
        },
    }

    messages = _build_messages(context)

    assert "positive centipawns favor that side" in messages[0]["content"]
    assert "negative mate value means evaluation_perspective is getting mated" in (
        messages[0]["content"]
    )
    assert "must never be described as inferior" in messages[0]["content"]
    assert "not a position evaluation or player identity" in messages[0]["content"]
    assert '"recommended_is_engine_best":true' in messages[1]["content"]
    assert '"source":"Stockfish"' in messages[1]["content"]
    assert '"played_move":null' in messages[1]["content"]


@pytest.mark.parametrize(
    ("perspective", "mate_value", "valid_claim"),
    [
        ("White", 5, "Forced mate in 5 against Black."),
        ("Black", -5, "Forced mate in 5 against Black."),
        ("Black", 5, "Forced mate in 5 against White."),
        ("White", -5, "Forced mate in 5 against White."),
    ],
)
def test_mate_interpretation_is_checked_for_either_side(
    perspective,
    mate_value,
    valid_claim,
):
    context = {
        "evaluation_perspective": perspective,
        "evaluation_after": {"type": "mate", "value": mate_value},
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "recommended_is_engine_best": True,
    }
    wrong_side = "White" if "against Black" in valid_claim else "Black"

    assert explanation_is_consistent(valid_claim, context)
    assert not explanation_is_consistent(
        f"Forced mate in 5 against {wrong_side}.",
        context,
    )


def test_move_equality_is_validated_from_the_move_strings():
    context = {
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "recommended_is_engine_best": False,
    }

    assert not explanation_is_consistent(
        "Kc7 is not Stockfish's best move.",
        context,
    )


def test_missing_pv_rejects_unverified_line_and_capture():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "recommended_is_engine_best": True,
        "principal_variations": {
            "played_move": None,
            "recommended_move": None,
        },
        "move_features": {
            "recommended_move": {"is_capture": False},
        },
    }

    assert not explanation_is_consistent(
        "The line is Kc7 -> Qh4, which captures the queen.",
        context,
    )


def test_capture_claim_must_match_the_move_that_captures():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "move_features": {
            "played_move": {
                "is_capture": True,
                "captured_piece": "p",
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert not explanation_is_consistent("Kc7 captures the queen.", context)
    assert explanation_is_consistent("Bxf7+ captures a pawn.", context)
    assert not explanation_is_consistent("Bxf7+ captures a queen.", context)


def test_explicit_line_must_match_supplied_stockfish_pv():
    context = {
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "recommended_is_engine_best": True,
        "candidate_moves": [{"move": "e4"}],
        "principal_variations": {
            "recommended_move": {
                "source": "Stockfish",
                "moves": ["Kc7", "Kb6", "Qb3"],
            },
        },
    }

    assert explanation_is_consistent("Line: Kc7, then Kb6.", context)
    assert not explanation_is_consistent("Line: Kc7 -> Qh4.", context)
    assert not explanation_is_consistent("Kc7, then e4.", context)
    assert not explanation_is_consistent(
        "Kc7 threatens mate.",
        context,
    )
    assert explanation_is_consistent(
        "Kc7 threatens a fork.",
        {
            **context,
            "verified_chess_claims": ["Kc7 threatens a fork"],
        },
    )


def test_unlisted_move_is_rejected_even_without_variation_syntax():
    context = {
        **LESSON_CONTEXT,
        "principal_variations": {},
    }

    assert not explanation_is_consistent(
        "After Qh4, the queen moves to h4.",
        context,
    )


def test_attack_claim_requires_position_feature_or_verified_fact():
    context = {
        **LESSON_CONTEXT,
        "move_features": {
            "recommended_move": {"gives_check": False},
        },
    }

    assert not explanation_is_consistent("Nf3 attacks the king.", context)
    assert explanation_is_consistent(
        "Nf3 attacks the king.",
        {
            **context,
            "move_features": {
                "recommended_move": {"gives_check": True},
            },
        },
    )


def test_piece_and_square_claims_are_checked_against_supplied_position():
    assert explanation_is_consistent(
        "The white queen is on d1.",
        LESSON_CONTEXT,
    )
    assert not explanation_is_consistent(
        "The queen is on f3.",
        LESSON_CONTEXT,
    )
    assert explanation_is_consistent(
        "Nf3 moves the knight to f3.",
        LESSON_CONTEXT,
    )
    assert not explanation_is_consistent(
        "Nf3 moves the bishop to f3.",
        LESSON_CONTEXT,
    )


def test_validator_rejects_reclassified_moves_and_new_numeric_evaluations():
    context = {
        **LESSON_CONTEXT,
        "classification": "Inaccuracy",
    }

    assert explanation_is_consistent(
        "This was an inaccuracy because the position worsened.",
        context,
    )
    assert not explanation_is_consistent(
        "The played move was a blunder.",
        context,
    )
    assert not explanation_is_consistent(
        "The evaluation is +3.2 pawns.",
        context,
    )


def test_validator_rejects_rating_misuse_and_safe_claim_with_mate():
    context = {
        "target_rating": 451,
        "evaluation_perspective": "Black",
        "evaluation_after": {"type": "mate", "value": -5},
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "recommended_is_engine_best": True,
    }

    assert not explanation_is_consistent(
        "The position is evaluated at 451 pawns.",
        context,
    )
    assert not explanation_is_consistent(
        "The player is number 451.",
        context,
    )
    assert not explanation_is_consistent("Black's king is safe.", context)


def test_identical_move_contradiction_uses_rule_based_fallback(monkeypatch):
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "engine_best_move": "Nf3",
        "recommended_is_engine_best": True,
    }
    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "true")
    monkeypatch.setattr(
        "core.explainer.generate_explanation",
        lambda lesson_context: (
            "The recommendation is inferior to Stockfish's best move."
        ),
    )

    explanation = explain_move(
        chess.Board(),
        "Nf3",
        "Nf3",
        context=context,
    )

    assert "also Stockfish's strongest candidate move" in explanation
    assert "inferior" not in explanation


def test_identical_move_validator_allows_played_move_to_be_called_worse():
    context = {
        "played_move": "Ke8",
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "recommended_is_engine_best": True,
    }

    assert explanation_is_consistent(
        "Ke8 was worse than Kc7, which is also Stockfish's best move.",
        context,
    )


def test_valid_llm_move_comparison_is_completed_deterministically(monkeypatch):
    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "true")
    monkeypatch.setattr(
        "core.explainer.generate_explanation",
        lambda context: "Develop your knight.",
    )

    same = explain_move(
        chess.Board(),
        "Nf3",
        "Nf3",
        context={
            **LESSON_CONTEXT,
            "recommended_move": "Nf3",
            "engine_best_move": "Nf3",
            "recommended_is_engine_best": True,
        },
    )
    different = explain_move(
        chess.Board(),
        "Nf3",
        "e4",
        context=LESSON_CONTEXT,
    )

    assert "Nf3, is also Stockfish's best move" in same
    assert "Stockfish's strongest candidate is e4" in different


def test_connection_failure_returns_none(monkeypatch, caplog):
    def mock_post(*args, **kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr("core.llm_explainer.requests.post", mock_post)

    with caplog.at_level(logging.WARNING):
        assert generate_explanation(LESSON_CONTEXT) is None

    assert "unavailable" in caplog.text


def test_timeout_returns_none(monkeypatch, caplog):
    def mock_post(*args, **kwargs):
        raise requests.Timeout

    monkeypatch.setattr("core.llm_explainer.requests.post", mock_post)

    with caplog.at_level(logging.WARNING):
        assert generate_explanation(LESSON_CONTEXT) is None

    assert "timed out" in caplog.text


def test_malformed_response_returns_none(monkeypatch, caplog):
    monkeypatch.setattr(
        "core.llm_explainer.requests.post",
        lambda *args, **kwargs: MockResponse(json_error=ValueError("bad json")),
    )

    with caplog.at_level(logging.WARNING):
        assert generate_explanation(LESSON_CONTEXT) is None

    assert "invalid JSON" in caplog.text


def test_empty_response_returns_none(monkeypatch, caplog):
    monkeypatch.setattr(
        "core.llm_explainer.requests.post",
        lambda *args, **kwargs: MockResponse({"message": {"content": "  "}}),
    )

    with caplog.at_level(logging.WARNING):
        assert generate_explanation(LESSON_CONTEXT) is None

    assert "empty explanation" in caplog.text


def test_http_error_returns_none(monkeypatch, caplog):
    error_response = MockResponse()
    error_response.status_code = 503

    def raise_http_error():
        raise requests.HTTPError(response=error_response)

    error_response.raise_for_status = raise_http_error
    monkeypatch.setattr(
        "core.llm_explainer.requests.post",
        lambda *args, **kwargs: error_response,
    )

    with caplog.at_level(logging.WARNING):
        assert generate_explanation(LESSON_CONTEXT) is None

    assert "HTTP 503" in caplog.text


def test_disabled_llm_uses_rule_based_explanation(monkeypatch):
    def unexpected_llm_call(context):
        raise AssertionError("LLM should not be called when disabled")

    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "false")
    monkeypatch.setattr("core.explainer.generate_explanation", unexpected_llm_call)

    explanation = explain_move(
        chess.Board(),
        "Nf3",
        "e4",
        context=LESSON_CONTEXT,
    )

    assert "developing your knight" in explanation
    assert "Stockfish's strongest candidate is e4" in explanation


def test_failed_llm_uses_rule_based_fallback(monkeypatch):
    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "true")
    monkeypatch.setattr(
        "core.explainer.generate_explanation",
        lambda context: None,
    )

    explanation = explain_move(
        chess.Board(),
        "Nf3",
        "e4",
        context=LESSON_CONTEXT,
    )

    assert "developing your knight" in explanation
    assert "Stockfish's strongest candidate is e4" in explanation


def test_legacy_call_without_context_keeps_rule_based_output(monkeypatch):
    def unexpected_llm_call(context):
        raise AssertionError("LLM should not be called without context")

    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "true")
    monkeypatch.setattr("core.explainer.generate_explanation", unexpected_llm_call)

    explanation = explain_move(chess.Board(), "Nf3", "e4")

    assert "developing your knight" in explanation
    assert "Stockfish's strongest candidate is e4" in explanation
