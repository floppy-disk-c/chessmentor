import logging

import chess
import requests

from core.explainer import explain_move
from core.llm_explainer import generate_explanation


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
        "recommended_move": {"moving_piece": "N", "material_change": 0},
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
