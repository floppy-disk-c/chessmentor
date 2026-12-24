import copy
import json
import logging

import chess
import pytest
import requests

from core.explainer import explain_move
from core.review_packet import (
    CLASSIFICATION_CATEGORIES,
    build_review_packet,
)
from core.llm_explainer import (
    _build_messages,
    _compact_game_prompt_packet,
    explanation_is_consistent,
    generate_explanation,
    generate_game_response,
)
from core.explainer import explain_move_with_source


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

NUMERIC_CONTEXT = {
    "evaluation_perspective": "Black",
    "played_move": "Qxh3",
    "recommended_move": "Nf6",
    "engine_best_move": "Nf6",
    "evaluation_before": {"type": "cp", "value": 143},
    "evaluation_after": {"type": "cp", "value": -141},
    "evaluation_after_best": {"type": "cp", "value": 143},
    "centipawn_loss": 284,
    "best_win_probability": 0.628675,
    "played_win_probability": 0.373045,
    "win_probability_loss": 0.25563,
    "candidate_moves": [
        {
            "move": "Nf6",
            "evaluation": 1.43,
            "score": {"type": "cp", "value": 143},
        },
        {
            "move": "Bb4+",
            "evaluation": 0.33,
            "score": {"type": "cp", "value": 33},
        },
    ],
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


def _game_prompt_packet():
    pgn = (
        '[Event "Full game"]\n[White "Alice"]\n[Black "Bob"]\n\n'
        "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *"
    )
    moves = []
    for ply_number in range(1, 31):
        classification = (
            "Brilliant" if ply_number == 1
            else "Mistake" if ply_number == 6
            else "Good"
        )
        move = {
            "move_id": f"M{ply_number:03d}",
            "ply_index": ply_number,
            "move_number": (ply_number + 1) // 2,
            "player": "White" if ply_number % 2 else "Black",
            "played_move": "e4",
            "classification": classification,
            "should_explain": ply_number in {1, 6},
            "fen": "fen-" + ("x" * 80),
            "selection_reasons": ["Move selected for explanation"],
            "selection_priority": 100,
            "engine_best_move": "Nf3",
            "centipawn_loss": 45,
            "win_probability_loss": 0.08,
            "best_win_probability": 0.55,
            "played_win_probability": 0.47,
            "score_before": {"type": "cp", "value": 20},
            "score_after": {"type": "cp", "value": -25},
            "score_after_best": {"type": "cp", "value": 20},
            "second_best_score": {"type": "cp", "value": 10},
            "mate_loss": None,
            "brilliant_evidence": {
                "verified": classification == "Brilliant",
                "reasons": ["Verified tactical resource"],
            },
            "candidate_moves": [
                {
                    "move": "Nf3",
                    "evaluation": 0.2,
                    "score": {"type": "cp", "value": 20},
                },
                {
                    "move": "d4",
                    "evaluation": 0.1,
                    "score": {"type": "cp", "value": 10},
                },
            ],
            "available_principal_variations": {
                "Nf3": ["Nf3", "Nc6", "Bb5"],
            },
        }
        if ply_number == 6:
            move["mate_loss"] = {
                "played": -3,
                "best": None,
                "played_distance": 3,
                "best_distance": None,
            }
        moves.append(move)

    return build_review_packet(
        {
            "game_id": "game-1",
            "white_player": "Alice",
            "black_player": "Bob",
            "me": "Alice",
            "my_colour": "White",
            "result": "*",
        },
        pgn,
        moves,
        review_id="review-123",
    )


def test_game_prompt_uses_compact_projection_and_one_groq_request(monkeypatch):
    captured = {}
    raw_response = '{"choices":[{"message":{"content":"{}"}}]}'

    class RawResponse:
        text = raw_response

        def raise_for_status(self):
            return None

    def mock_post(url, *, json, headers, timeout):
        captured["call_count"] = captured.get("call_count", 0) + 1
        captured.update(url=url, request=json, headers=headers, timeout=timeout)
        return RawResponse()

    packet = _game_prompt_packet()
    original_packet = copy.deepcopy(packet)
    monkeypatch.setattr("core.llm_explainer.requests.post", mock_post)
    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "true")
    monkeypatch.setenv("CHESSMENTOR_LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-secret")
    monkeypatch.setenv("CHESSMENTOR_GROQ_MODEL", "test-model")

    assert generate_game_response(packet) == raw_response
    assert captured["url"] == (
        "https://api.groq.com/openai/v1/chat/completions"
    )
    assert captured["request"]["model"] == "test-model"
    assert captured["request"]["stream"] is False
    assert captured["call_count"] == 1
    assert captured["request"]["max_completion_tokens"] >= 360
    assert "1. e4 e5" in captured["request"]["messages"][1]["content"]
    assert "chronological game order" in (
        captured["request"]["messages"][0]["content"]
    )
    system_prompt = captured["request"]["messages"][0]["content"]
    assert "score.value is in centipawns when score.type is cp" in system_prompt
    assert "candidate_moves[].evaluation is in pawns" in system_prompt
    assert "centipawn_loss is in centipawns" in system_prompt
    assert "fractions from 0 to 1" in system_prompt
    assert (
        "player whose move is being explained, and win probabilities are "
        "for that same player"
        in system_prompt
    )
    assert "A position evaluation describes the position" in system_prompt
    assert (
        "centipawn_loss is the evaluation lost by choosing the played move"
        in system_prompt
    )
    assert (
        "win-probability loss is the change in winning probability"
        in system_prompt
    )
    assert "Never label a pawn-unit value as centipawns" in system_prompt
    assert (
        "Prefer qualitative explanations; quote numerical evaluations only "
        "when useful and with the correct units"
    ) in system_prompt
    assert "test-groq-secret" not in str(captured["request"])
    assert packet == original_packet

    prompt_content = captured["request"]["messages"][1]["content"]
    prompt_packet = json.loads(prompt_content.split("\n", 1)[1])
    original_size = len(json.dumps(
        packet,
        ensure_ascii=True,
        separators=(",", ":"),
    ))
    compact_size = len(json.dumps(
        prompt_packet,
        ensure_ascii=True,
        separators=(",", ":"),
    ))
    assert compact_size < original_size * 0.4
    assert prompt_packet["game"]["pgn"] == packet["game"]["pgn"]
    assert tuple(prompt_packet["move_classifications"]) == (
        CLASSIFICATION_CATEGORIES
    )
    assert prompt_packet["move_classifications"]["Great"] == []
    assert prompt_packet["move_classifications"]["Blunder"] == []
    assert [
        (member["move_id"], member["ply_number"])
        for member in prompt_packet["move_classifications"]["Good"]
    ] == [
        (f"M{ply:03d}", ply)
        for ply in range(2, 31)
        if ply != 6
    ]

    requested = prompt_packet["explanation_requests"]
    assert [
        (move["move_id"], move["ply_number"])
        for move in requested
    ] == [("M001", 1), ("M006", 6)]
    assert len(requested) == 2
    assert "stockfish_data" not in prompt_packet
    assert '"position_fen":' not in str(prompt_packet)
    assert "selection_priority" not in str(prompt_packet)
    assert "depth" not in str(prompt_packet)
    brilliant_evidence = requested[0]["stockfish_evidence"]
    assert brilliant_evidence["brilliant_evidence"]["verified"] is True
    assert brilliant_evidence["candidate_moves"]
    assert brilliant_evidence["principal_variations"] == [
        ["Nf3", "Nc6", "Bb5"],
    ]
    mistake_evidence = requested[1]["stockfish_evidence"]
    assert mistake_evidence["score_before"] == {"type": "cp", "value": 20}
    assert mistake_evidence["score_after"] == {"type": "cp", "value": -25}
    assert mistake_evidence["mate_loss"]["played"] == -3
    assert "score_after_best" not in mistake_evidence


def test_compact_projection_preserves_tactical_position_evidence():
    fen = chess.STARTING_FEN
    packet = {
        "game": {
            "game_id": "game-1",
            "white_player": "Alice",
            "black_player": "Bob",
            "me": "Alice",
            "my_colour": "White",
            "result": "*",
            "pgn": "1. e4 *",
        },
        "move_classifications": {
            category: []
            for category in CLASSIFICATION_CATEGORIES
        },
        "stockfish_data": [
            {
                "move_id": "M001",
                "played_move": "e4",
                "position_fen": fen,
                "candidate_moves": [
                    {
                        "move": "e4",
                        "evaluation": 0.25,
                        "score": {"type": "cp", "value": 25},
                    },
                ],
                "principal_variations": {
                    "e4": ["e4", "e5", "Nf3"],
                },
            },
        ],
        "explanation_requests": [
            {
                "move_id": "M001",
                "ply_number": 1,
                "move": "1.e4",
                "player_colour": "White",
                "classification": "Good",
                "explanation": "",
            },
        ],
    }

    compact = _compact_game_prompt_packet(packet)
    evidence = compact["explanation_requests"][0]["stockfish_evidence"]

    assert evidence["position_fen_before"] == fen
    assert evidence["played_move"] == "e4"
    assert evidence["moving_piece"] == "P"
    assert evidence["captured_piece"] is None
    assert evidence["from_square"] == "e2"
    assert evidence["to_square"] == "e4"
    assert evidence["gives_check"] is False
    assert evidence["is_capture"] is False
    assert evidence["is_castling"] is False
    assert evidence["material_change"] == 0
    assert evidence["principal_variations"] == [["e4", "e5", "Nf3"]]
    assert evidence["candidate_moves"][0]["evaluation"] == 0.25
    board_after = chess.Board(evidence["position_fen_after"])
    assert board_after.piece_at(chess.E4).symbol() == "P"


@pytest.mark.parametrize(
    ("fen", "played_move", "expected"),
    [
        (
            "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
            "O-O",
            {
                "moving_piece": "K",
                "captured_piece": None,
                "from_square": "e1",
                "to_square": "g1",
                "gives_check": False,
                "is_capture": False,
                "is_castling": True,
            },
        ),
        (
            "3k4/8/8/3r4/8/8/8/3R3K w - - 0 1",
            "Rxd5",
            {
                "moving_piece": "R",
                "captured_piece": "r",
                "from_square": "d1",
                "to_square": "d5",
                "gives_check": True,
                "is_capture": True,
                "is_castling": False,
            },
        ),
        (
            "7k/4P3/8/8/8/8/8/7K w - - 0 1",
            "e8=Q",
            {
                "moving_piece": "P",
                "captured_piece": None,
                "from_square": "e7",
                "to_square": "e8",
                "gives_check": True,
                "is_capture": False,
                "is_castling": False,
            },
        ),
        (
            "3rk3/4P3/8/8/8/8/8/4K3 w - - 0 1",
            "exd8=Q",
            {
                "moving_piece": "P",
                "captured_piece": "r",
                "from_square": "e7",
                "to_square": "d8",
                "gives_check": True,
                "is_capture": True,
                "is_castling": False,
            },
        ),
        (
            "7k/8/8/3pP3/8/8/8/7K w - d6 0 2",
            "exd6",
            {
                "moving_piece": "P",
                "captured_piece": "p",
                "from_square": "e5",
                "to_square": "d6",
                "gives_check": False,
                "is_capture": True,
                "is_castling": False,
            },
        ),
    ],
)
def test_compact_projection_special_move_features(
    fen,
    played_move,
    expected,
):
    packet = {
        "game": {
            "game_id": "game-1",
            "white_player": "Alice",
            "black_player": "Bob",
            "me": "Alice",
            "my_colour": "White",
            "result": "*",
            "pgn": "*",
        },
        "move_classifications": {
            category: []
            for category in CLASSIFICATION_CATEGORIES
        },
        "stockfish_data": [
            {
                "move_id": "M001",
                "played_move": played_move,
                "position_fen": fen,
            },
        ],
        "explanation_requests": [
            {
                "move_id": "M001",
                "ply_number": 1,
                "move": played_move,
                "player_colour": "White",
                "classification": "Good",
                "explanation": "",
            },
        ],
    }

    evidence = _compact_game_prompt_packet(packet)["explanation_requests"][0][
        "stockfish_evidence"
    ]
    for field, value in expected.items():
        assert evidence[field] == value
    assert evidence["position_fen_before"] == fen
    assert isinstance(evidence["position_fen_after"], str)
    assert chess.Board(evidence["position_fen_after"]).is_valid()


@pytest.mark.parametrize(
    ("fen", "played_move"),
    [
        ("not-a-fen", "e4"),
        (
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            "Zz9",
        ),
    ],
)
def test_compact_projection_invalid_fen_or_illegal_san_is_partial(
    fen,
    played_move,
):
    packet = {
        "game": {
            "game_id": "game-1",
            "white_player": "Alice",
            "black_player": "Bob",
            "me": "Alice",
            "my_colour": "White",
            "result": "*",
            "pgn": "*",
        },
        "move_classifications": {
            category: []
            for category in CLASSIFICATION_CATEGORIES
        },
        "stockfish_data": [
            {
                "move_id": "M001",
                "played_move": played_move,
                "position_fen": fen,
            },
        ],
        "explanation_requests": [
            {
                "move_id": "M001",
                "ply_number": 1,
                "move": played_move,
                "player_colour": "White",
                "classification": "Good",
                "explanation": "",
            },
        ],
    }

    evidence = _compact_game_prompt_packet(packet)["explanation_requests"][0][
        "stockfish_evidence"
    ]
    assert evidence["position_fen_before"] == fen
    assert evidence["played_move"] == played_move
    assert "position_fen_after" not in evidence
    assert "moving_piece" not in evidence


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


def test_scholars_mate_m006_mating_threat_is_verified_from_stockfish_pv():
    position_fen = (
        "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/"
        "RNB1K1NR b KQkq - 3 3"
    )
    context = {
        "fen": position_fen,
        "position_fen": position_fen,
        "played_move": "Nf6",
        "engine_best_move": "g6",
        "evaluation_perspective": "Black",
        "evaluation_after": {"type": "mate", "value": -1},
        "win_probability_loss": 0.5330902822991305,
        "best_win_probability": 0.5330902822991305,
        "played_win_probability": 0.0,
        "candidate_moves": [
            {"move": "g6"},
            {"move": "Qe7"},
        ],
        "principal_variations_source": "Stockfish",
        "principal_variations": {
            "Nf6": ["Nf6", "Qxf7#"],
            "g6": [
                "g6",
                "Qf3",
                "Nf6",
                "Ne2",
                "Bg7",
                "d3",
                "O-O",
                "Bb3",
                "Na5",
                "h3",
                "Nxb3",
                "axb3",
                "d5",
                "Bg5",
                "d4",
            ],
        },
    }

    assert explanation_is_consistent(
        "Black's move fails to address White's immediate mating threat on f7.",
        context,
    )

    lesson_context = {
        key: value
        for key, value in context.items()
        if key not in {"position_fen", "principal_variations_source"}
    }
    lesson_context.update({
        "recommended_move": "g6",
        "classification": "Blunder",
    })
    lesson_context["principal_variations"] = {
        "played_move": {
            "source": "Stockfish",
            "moves": ["Nf6", "Qxf7#"],
        },
        "recommended_move": {
            "source": "Stockfish",
            "moves": ["g6", "Qf3", "Nf6"],
        },
        "engine_best_move": {
            "source": "Stockfish",
            "moves": ["g6", "Qf3", "Nf6"],
        },
    }
    assert explanation_is_consistent(
        "Black's 3...Nf6 is a blunder because it fails to address White's "
        "immediate mating threat on f7. Stockfish shows the best move was "
        "3...g6, which would have kept the position balanced with a win "
        "probability of about 53%. By playing 3...Nf6, Black allowed "
        "4.Qxf7# and the engine records a loss of the game (mate in 1).",
        lesson_context,
    )


def _m006_threat_context(principal_variations, *, trusted=False):
    fen = (
        "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/"
        "RNB1K1NR b KQkq - 3 3"
    )
    context = {
        "fen": fen,
        "position_fen": fen,
        "played_move": "Nf6",
        "evaluation_perspective": "Black",
        "evaluation_after": {"type": "mate", "value": -1},
        "principal_variations": principal_variations,
    }
    if trusted:
        context["principal_variations_source"] = "Stockfish"
    return context


@pytest.mark.parametrize(
    "claim",
    [
        "White's immediate mating threat on f7.",
        "White threatens immediate mate on f7.",
        "White threatens checkmate at f7.",
        "White has a mate threat on f7.",
    ],
)
def test_mating_threat_wording_requires_matching_side_and_square(claim):
    context = _m006_threat_context(
        {"Nf6": ["Nf6", "Qxf7#"]},
        trusted=True,
    )

    assert explanation_is_consistent(claim, context)


def test_mating_threat_with_wrong_square_or_side_is_rejected():
    context = _m006_threat_context(
        {"Nf6": ["Nf6", "Qxf7#"]},
        trusted=True,
    )

    assert not explanation_is_consistent(
        "White threatens immediate mate on h7.",
        context,
    )
    assert not explanation_is_consistent(
        "Black threatens immediate mate on f7.",
        context,
    )


def test_supported_mating_threat_does_not_authorize_another_claim():
    context = _m006_threat_context(
        {"Nf6": ["Nf6", "Qxf7#"]},
        trusted=True,
    )

    assert not explanation_is_consistent(
        "White has an immediate mating threat on f7. "
        "Black threatens immediate mate on f7.",
        context,
    )


def test_mating_threat_with_conflicting_squares_is_rejected():
    context = _m006_threat_context(
        {"Nf6": ["Nf6", "Qxf7#"]},
        trusted=True,
    )

    assert not explanation_is_consistent(
        "White has an immediate mating threat on f7 and h7.",
        context,
    )


def test_immediate_mating_threat_without_supporting_pv_is_rejected():
    context = {
        "fen": (
            "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/"
            "RNB1K1NR b KQkq - 3 3"
        ),
        "played_move": "Nf6",
        "principal_variations": {},
    }

    assert not explanation_is_consistent(
        "White has an immediate mating threat on f7.",
        context,
    )


def test_raw_pv_without_stockfish_provenance_is_rejected():
    context = _m006_threat_context({"Nf6": ["Nf6", "Qxf7#"]})

    assert not explanation_is_consistent(
        "White has an immediate mating threat on f7.",
        context,
    )


@pytest.mark.parametrize(
    "principal_variations",
    [
        {"Nf6": ["Nf6", "Qxf6#"]},
        {"g6": ["g6", "Qf3", "Nf6", "Ne2", "Bg7"]},
    ],
)
def test_illegal_or_unrelated_pv_does_not_verify_mating_threat(
    principal_variations,
):
    context = {
        "position_fen": (
            "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/"
            "RNB1K1NR b KQkq - 3 3"
        ),
        "played_move": "Nf6",
        "principal_variations_source": "Stockfish",
        "principal_variations": principal_variations,
    }

    assert not explanation_is_consistent(
        "White has an immediate mating threat on f7.",
        context,
    )


def test_legal_pv_that_does_not_reach_mate_does_not_verify_threat():
    context = {
        "position_fen": (
            "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/"
            "RNB1K1NR b KQkq - 3 3"
        ),
        "played_move": "Nf6",
        "principal_variations_source": "Stockfish",
        "principal_variations": {"Nf6": ["Nf6", "Qe2"]},
    }

    assert not explanation_is_consistent(
        "White has an immediate mating threat on f7.",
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


def test_capture_claim_validates_capturing_and_captured_pieces():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "from_square": "d5",
                "to_square": "f7",
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert explanation_is_consistent(
        "A bishop Bxf7+ captures a pawn.",
        context,
    )
    assert not explanation_is_consistent(
        "A queen Bxf7+ captures a pawn.",
        context,
    )
    assert explanation_is_consistent("Bxf7+ captures pawn.", context)
    assert not explanation_is_consistent("Bxf7+ captures queen.", context)
    assert not explanation_is_consistent(
        "Bxf7+ captures knight.",
        context,
    )


def test_capture_claim_validates_destination_square():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "from_square": "d5",
                "to_square": "f7",
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert explanation_is_consistent(
        "Bxf7+ captures a pawn on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Bxf7+ captures a pawn on h8.",
        context,
    )


def test_capture_claims_are_validated_independently():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Qxe5+",
        "engine_best_move": "Qxe5+",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "f7",
            },
            "recommended_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
            "engine_best_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
        },
    }

    assert explanation_is_consistent(
        "Bxf7+ captures a pawn and Qxe5+ captures a knight.",
        context,
    )
    assert not explanation_is_consistent(
        "Bxf7+ captures a pawn and Qxe5+ captures a queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Bxf7+ captures a pawn, then Qxe5+ captures a rook.",
        context,
    )


def test_capture_claim_attribution_uses_explicit_roles():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Qxe5+",
        "engine_best_move": "Qxe5+",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "f7",
            },
            "recommended_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
            "engine_best_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
        },
    }

    assert explanation_is_consistent(
        "The played move captures a pawn.",
        context,
    )
    assert not explanation_is_consistent(
        "The played move captures a knight.",
        context,
    )
    assert explanation_is_consistent(
        "The recommended move captures a knight.",
        context,
    )
    assert not explanation_is_consistent(
        "The recommended move captures a pawn.",
        context,
    )
    assert explanation_is_consistent(
        "The engine-best move captures a knight.",
        context,
    )
    assert not explanation_is_consistent(
        "The engine-best move captures a pawn.",
        context,
    )


def test_en_passant_capture_validates_capturing_piece():
    context = {
        "played_move": "exd6",
        "recommended_move": "Nf3",
        "engine_best_move": "Nf3",
        "move_features": {
            "played_move": {
                "moving_piece": "P",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "d6",
                "is_en_passant": True,
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert explanation_is_consistent(
        "A pawn exd6 captures a pawn.",
        context,
    )
    assert not explanation_is_consistent(
        "A bishop exd6 captures a pawn.",
        context,
    )
    assert not explanation_is_consistent(
        "A pawn exd6 captures a rook.",
        context,
    )


def test_promotion_capture_validates_capturing_and_captured_pieces():
    context = {
        "played_move": "exd8=Q+",
        "recommended_move": "Ke2",
        "engine_best_move": "Ke2",
        "move_features": {
            "played_move": {
                "moving_piece": "P",
                "is_capture": True,
                "captured_piece": "r",
                "to_square": "d8",
                "is_en_passant": False,
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert explanation_is_consistent(
        "A pawn exd8=Q+ captures a rook.",
        context,
    )
    assert not explanation_is_consistent(
        "A queen exd8=Q+ captures a rook.",
        context,
    )
    assert not explanation_is_consistent(
        "A pawn exd8=Q+ captures a queen.",
        context,
    )


def test_multiple_legitimate_captures_with_different_pieces():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Qxe5+",
        "engine_best_move": "Qxe5+",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "f7",
            },
            "recommended_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
            "engine_best_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
        },
    }

    assert explanation_is_consistent(
        "Bxf7+ captures a pawn. Qxe5+ captures a knight.",
        context,
    )


def test_capture_alternative_pieces_must_all_be_supported():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Qxe5+",
        "engine_best_move": "Qxe5+",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "f7",
            },
            "recommended_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
            "engine_best_move": {
                "moving_piece": "q",
                "is_capture": True,
                "captured_piece": "n",
                "to_square": "e5",
            },
        },
    }

    assert not explanation_is_consistent(
        "The move captures a pawn or rook.",
        context,
    )
    assert explanation_is_consistent(
        "Bxf7+ captures a pawn.",
        context,
    )


def test_multiple_captured_objects_are_each_validated():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "f7",
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert not explanation_is_consistent(
        "Bxf7+ captures a pawn and a queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Bxf7+ captures pawn, queen.",
        context,
    )
    assert explanation_is_consistent(
        "Bxf7+ captures a pawn.",
        context,
    )


def test_capture_capturing_piece_alternatives_are_rejected():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "f7",
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert not explanation_is_consistent(
        "A queen or bishop Bxf7+ captures a pawn.",
        context,
    )
    assert not explanation_is_consistent(
        "A queen and bishop Bxf7+ captures a pawn.",
        context,
    )
    assert explanation_is_consistent(
        "A bishop Bxf7+ captures a pawn.",
        context,
    )


def test_capture_material_gain_synonyms_are_validated():
    context = {
        "played_move": "Bxf7+",
        "recommended_move": "Kc7",
        "engine_best_move": "Kc7",
        "move_features": {
            "played_move": {
                "moving_piece": "b",
                "is_capture": True,
                "captured_piece": "p",
                "to_square": "f7",
            },
            "recommended_move": {"is_capture": False},
            "engine_best_move": {"is_capture": False},
        },
    }

    assert explanation_is_consistent(
        "Bxf7+ wins a pawn.",
        context,
    )
    assert explanation_is_consistent(
        "Bxf7+ gains a pawn.",
        context,
    )
    assert explanation_is_consistent(
        "Bxf7+ takes a pawn.",
        context,
    )
    assert explanation_is_consistent(
        "Bxf7+ captures a piece.",
        context,
    )
    assert explanation_is_consistent(
        "Bxf7+ seizes a piece.",
        context,
    )
    assert not explanation_is_consistent(
        "Bxf7+ won a queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Bxf7+ gained a queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Bxf7+ seizes a queen.",
        context,
    )
    assert not explanation_is_consistent(
        "The position gains a pawn.",
        context,
    )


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
    assert not explanation_is_consistent(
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


def test_attack_target_must_match_verified_evidence():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "verified_chess_claims": ["Nf3 attacks the queen"],
    }

    assert not explanation_is_consistent(
        "Nf3 attacks the queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 attacks the rook.",
        context,
    )
    assert not explanation_is_consistent(
        "Kc7 attacks the queen.",
        context,
    )


def test_fork_participants_must_match_verified_evidence():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "verified_chess_claims": [
            "Nf3 threatens a fork involving the knight and queen",
        ],
    }

    assert not explanation_is_consistent(
        "Nf3 threatens a fork.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 forks the knight and queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 forks the bishop and rook.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a fork involving the king and rook.",
        context,
    )


def test_tactical_motifs_require_matching_verified_category():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "verified_chess_claims": ["Nf3 threatens a fork"],
    }

    assert not explanation_is_consistent(
        "Nf3 threatens a fork.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a pin.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a skewer.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a deflection.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a discovered attack.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a tactical combination.",
        context,
    )


def test_explicit_deflection_requires_verified_evidence():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "verified_chess_claims": [],
        "teaching_reasons": ["A useful quiet move"],
    }

    assert not explanation_is_consistent(
        "Nf3 deflects the rook.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a deflection of the rook.",
        {
            **context,
            "verified_chess_claims": [
                "Nf3 creates a deflection of the rook",
            ],
        },
    )


def test_threat_target_square_and_move_must_match_evidence():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "verified_chess_claims": [
            "Nf3 creates a threat against the rook on f7",
        ],
    }

    assert not explanation_is_consistent(
        "Nf3 creates a threat against the rook on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a threat against the queen on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a threat against the rook on h7.",
        context,
    )
    assert not explanation_is_consistent(
        "Bf1 creates a threat against the rook on f7.",
        context,
    )


def test_existing_threat_is_not_new_without_evidence():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "verified_chess_claims": [
            "Nf3 threatens the rook on f7",
        ],
    }

    assert not explanation_is_consistent(
        "Nf3 creates a new threat against the rook on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 preserves an already existing threat against the rook on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 threatens the rook on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 preserves an already existing threat against the rook on f7.",
        {
            **context,
            "verified_chess_claims": [
                "Nf3 preserves an already existing threat against the rook on f7",
            ],
        },
    )


def test_unrelated_teaching_reasons_do_not_authorize_tactics():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "teaching_reasons": ["Develops a minor piece"],
        "verified_chess_claims": [],
    }

    assert not explanation_is_consistent(
        "Nf3 threatens a fork.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a pin.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 attacks the queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a tactical sequence.",
        context,
    )


def test_explicit_san_move_and_square_are_separated():
    context = {
        "fen": (
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR "
            "w KQkq - 0 1"
        ),
        "played_move": "Bf1",
        "recommended_move": "Nf3",
        "engine_best_move": "Bf1",
        "move_features": {
            "played_move": {
                "moving_piece": "B",
                "is_capture": False,
                "gives_check": False,
                "from_square": "c1",
                "to_square": "f1",
            },
            "recommended_move": {
                "moving_piece": "N",
                "is_capture": False,
                "gives_check": False,
                "from_square": "g1",
                "to_square": "f3",
            },
            "engine_best_move": {
                "moving_piece": "B",
                "is_capture": False,
                "gives_check": False,
                "from_square": "c1",
                "to_square": "f1",
            },
        },
        "verified_chess_claims": [
            "Nf3 creates a threat against the rook on f7",
        ],
    }

    assert not explanation_is_consistent(
        "Bf1 creates a threat against the rook on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a threat against the rook on f7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a threat against the rook on h7.",
        context,
    )
    assert not explanation_is_consistent(
        "Bf1 creates a threat against the rook on h7.",
        context,
    )


def test_multiple_san_moves_and_square_references_are_separate():
    context = {
        "fen": (
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR "
            "w KQkq - 0 1"
        ),
        "played_move": "Bf1",
        "recommended_move": "Nf3",
        "engine_best_move": "Bf1",
        "move_features": {
            "played_move": {
                "moving_piece": "B",
                "is_capture": False,
                "gives_check": False,
                "from_square": "c1",
                "to_square": "f1",
            },
            "recommended_move": {
                "moving_piece": "N",
                "is_capture": False,
                "gives_check": False,
                "from_square": "g1",
                "to_square": "f3",
            },
        },
    }

    assert not explanation_is_consistent(
        "Bf1 then Nf3 threatens a rook on f7 and h7.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 then Bf1 threatens a rook on f7.",
        context,
    )


def test_verified_chess_claim_strings_are_not_trusted_as_evidence():
    context = {
        **LESSON_CONTEXT,
        "recommended_move": "Nf3",
        "verified_chess_claims": [
            "Nf3 attacks the queen",
            "Nf3 threatens a fork",
            "Nf3 creates a deflection",
        ],
    }

    assert not explanation_is_consistent(
        "Nf3 attacks the queen.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 threatens a fork.",
        context,
    )
    assert not explanation_is_consistent(
        "Nf3 creates a deflection.",
        context,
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


@pytest.mark.parametrize(
    "explanation",
    [
        "Qxh3 loses 284 cp.",
        "Qxh3 loses 2.84 pawns.",
        "The evaluation before Qxh3 was +1.43 pawns.",
        "The evaluation after Qxh3 is -141 cp.",
        "The evaluation after Qxh3 is -1.41 pawns.",
        "Nf6 keeps Black's evaluation at +1.43 pawns.",
        "White has the advantage at -1.41 pawns.",
        "Win probability falls from 63% to 37%.",
        "Win probability loss is 25.6%.",
        "Win probability loss is 0.26.",
    ],
)
def test_validator_accepts_numerical_claims_supported_by_stockfish(
    explanation,
):
    assert explanation_is_consistent(explanation, NUMERIC_CONTEXT)


@pytest.mark.parametrize(
    "explanation",
    [
        "Qxh3 loses 285 cp.",
        "Nf6 has an evaluation of +1.43 cp.",
        "Qxh3 has an evaluation of +1.43 pawns.",
        "The evaluation before Qxh3 was -1.41 pawns.",
        "The evaluation after Qxh3 was +1.43 pawns.",
        "The evaluation is +3.2 pawns.",
        "White has the advantage at +1.43 pawns.",
        "Win probability falls from 37% to 63%.",
        "Win probability drops by 40%.",
        "White's win probability is 63%.",
        "White's win probability falls from 63% to 37%.",
    ],
)
def test_validator_rejects_unsupported_numerical_claims(explanation):
    assert not explanation_is_consistent(explanation, NUMERIC_CONTEXT)


def test_validator_requires_evaluation_perspective_and_matching_side():
    context = {
        **NUMERIC_CONTEXT,
        "evaluation_perspective": "Invalid",
    }

    assert not explanation_is_consistent(
        "Nf6 keeps the evaluation at +1.43 pawns.",
        context,
    )
    assert not explanation_is_consistent(
        "White's evaluation after Nf6 is +1.43 pawns.",
        NUMERIC_CONTEXT,
    )


def test_validator_does_not_read_decimal_evaluation_as_move_number():
    context = {
        **NUMERIC_CONTEXT,
        "evaluation_before": {"type": "cp", "value": 257},
    }

    assert explanation_is_consistent(
        "The position evaluation before the move was +2.57 pawns.",
        context,
    )
    assert not explanation_is_consistent(
        "The position evaluation before the move was +2.57.",
        context,
    )


def test_validator_rejects_probability_claim_without_probability_evidence():
    context = {
        **NUMERIC_CONTEXT,
        "best_win_probability": None,
        "played_win_probability": None,
        "win_probability_loss": None,
    }

    assert not explanation_is_consistent(
        "Win probability is 63%.",
        context,
    )

    incomplete_context = {
        **NUMERIC_CONTEXT,
        "best_win_probability": None,
    }
    assert not explanation_is_consistent(
        "Win probability is 37%.",
        incomplete_context,
    )


def test_validator_binds_position_evaluations_to_their_evidence_field():
    assert not explanation_is_consistent(
        "The evaluation after the played move is +1.43 pawns.",
        NUMERIC_CONTEXT,
    )
    assert not explanation_is_consistent(
        "The position evaluation is +1.43 pawns.",
        NUMERIC_CONTEXT,
    )

    best_only_context = {
        **NUMERIC_CONTEXT,
        "evaluation_after_best": None,
    }
    assert explanation_is_consistent(
        "Nf6 keeps Black's evaluation at +1.43 pawns.",
        best_only_context,
    )

    conflicting_best_context = {
        **NUMERIC_CONTEXT,
        "candidate_moves": [
            {
                **NUMERIC_CONTEXT["candidate_moves"][0],
                "evaluation": 0.33,
            },
            NUMERIC_CONTEXT["candidate_moves"][1],
        ],
    }
    assert not explanation_is_consistent(
        "Nf6 keeps Black's evaluation at +1.43 pawns.",
        conflicting_best_context,
    )

    malformed_after_context = {
        **NUMERIC_CONTEXT,
        "evaluation_after": {"type": "cp", "value": "-141"},
    }
    assert not explanation_is_consistent(
        "The evaluation after Qxh3 is -141 cp.",
        malformed_after_context,
    )


def test_validator_scopes_each_evaluation_claim_to_its_own_clause():
    assert not explanation_is_consistent(
        "The evaluation after the move is +1.43 pawns, while the best "
        "evaluation is +1.43 pawns.",
        NUMERIC_CONTEXT,
    )
    assert not explanation_is_consistent(
        "The evaluation after Qxh3 is +1.43 pawns because Nf6 is the "
        "best move.",
        NUMERIC_CONTEXT,
    )
    assert explanation_is_consistent(
        "The evaluation before Qxh3 was +1.43 pawns and the evaluation "
        "after Qxh3 was -1.41 pawns.",
        NUMERIC_CONTEXT,
    )


def test_validator_checks_each_probability_range_independently():
    assert not explanation_is_consistent(
        "Win probability falls from 63% to 37%, then from 37% to 63%.",
        NUMERIC_CONTEXT,
    )


def test_validator_rejects_unquantified_contradictory_advantage_claim():
    context = {
        "evaluation_perspective": "Black",
        "played_move": "e4",
        "engine_best_move": "d4",
        "evaluation_before": {"type": "cp", "value": 143},
        "evaluation_after": None,
        "evaluation_after_best": {"type": "cp", "value": 143},
        "candidate_moves": [],
    }

    assert not explanation_is_consistent(
        "Black's evaluation before e4 is +1.43 pawns, but White is up.",
        context,
    )


def test_validator_treats_zero_evaluation_as_equal():
    context = {
        "evaluation_perspective": "Black",
        "played_move": "e4",
        "engine_best_move": "d4",
        "evaluation_before": {"type": "cp", "value": 0},
        "evaluation_after": None,
        "evaluation_after_best": None,
        "candidate_moves": [],
    }

    assert not explanation_is_consistent(
        "White has the advantage at 0 pawns.",
        context,
    )


def test_validator_accepts_unique_single_field_advantage_evidence():
    white_context = {
        "evaluation_perspective": "White",
        "played_move": "e4",
        "engine_best_move": "d4",
        "evaluation_before": {"type": "cp", "value": 143},
        "evaluation_after": None,
        "evaluation_after_best": None,
        "candidate_moves": [],
    }
    black_negative_context = {
        **white_context,
        "evaluation_perspective": "Black",
        "evaluation_before": {"type": "cp", "value": -143},
    }

    assert explanation_is_consistent(
        "White has the advantage at +1.43 pawns.",
        white_context,
    )
    assert explanation_is_consistent(
        "White has the advantage at -1.43 pawns.",
        black_negative_context,
    )


def test_validator_binds_probabilities_to_best_and_played_move_labels():
    assert explanation_is_consistent(
        "Win probability is 63% for the best move and 37% for the played move.",
        NUMERIC_CONTEXT,
    )
    assert not explanation_is_consistent(
        "Win probability is 37% for the best move and 63% for the played move.",
        NUMERIC_CONTEXT,
    )


def test_validator_checks_percentages_after_a_valid_probability_range():
    assert not explanation_is_consistent(
        "Win probability falls from 63% to 37%, then reaches 99%.",
        NUMERIC_CONTEXT,
    )


def test_validator_rejects_probability_ranges_with_mixed_units():
    context = {
        **NUMERIC_CONTEXT,
        "best_win_probability": 0.63,
        "played_win_probability": 0.0037,
        "win_probability_loss": 0.6263,
    }

    assert not explanation_is_consistent(
        "Win probability falls from 63% to 0.37.",
        context,
    )
    assert explanation_is_consistent(
        "Win probability falls from 0.63 to 0.37.",
        NUMERIC_CONTEXT,
    )


def test_validator_rejects_explicit_advantage_for_wrong_player():
    assert not explanation_is_consistent(
        "White is up in the evaluation at +1.43 pawns.",
        NUMERIC_CONTEXT,
    )


@pytest.mark.parametrize("qualifier", ["roughly", "approximately", "about"])
def test_validator_accepts_qualified_supported_centipawn_loss(qualifier):
    assert explanation_is_consistent(
        f"Qxh3 loses {qualifier} 284 cp.",
        NUMERIC_CONTEXT,
    )

    assert not explanation_is_consistent(
        f"Qxh3 loses {qualifier} 285 cp.",
        NUMERIC_CONTEXT,
    )


def test_validator_rejects_loss_attributed_to_a_different_move():
    assert not explanation_is_consistent(
        "Nf6 loses 284 cp.",
        NUMERIC_CONTEXT,
    )


def test_validator_rejects_contradictory_probability_evidence():
    context = {
        **NUMERIC_CONTEXT,
        "win_probability_loss": 0.8,
    }

    assert not explanation_is_consistent(
        "Win probability is 63%.",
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


def test_disabled_llm_reports_offline_explanation_source(monkeypatch):
    def unexpected_llm_call(context):
        raise AssertionError("LLM should not be called when disabled")

    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "false")
    monkeypatch.setattr(
        "core.explainer.generate_explanation",
        unexpected_llm_call,
    )

    explanation, source = explain_move_with_source(
        chess.Board(),
        "Nf3",
        "e4",
        context=LESSON_CONTEXT,
    )

    assert source == "offline"
    assert "developing your knight" in explanation
    assert "Stockfish's strongest candidate is e4" in explanation


def test_accepted_provider_explanation_reports_configured_source(monkeypatch):
    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "true")
    monkeypatch.setenv("CHESSMENTOR_LLM_PROVIDER", "groq")
    monkeypatch.setattr(
        "core.explainer.generate_explanation",
        lambda context: "Develop your knight.",
    )

    explanation, source = explain_move_with_source(
        chess.Board(),
        "Nf3",
        "e4",
        context=LESSON_CONTEXT,
    )

    assert source == "groq"
    assert explanation.startswith("Develop your knight.")


def test_rejected_provider_explanation_reports_offline_source(monkeypatch):
    monkeypatch.setenv("CHESSMENTOR_LLM_ENABLED", "true")
    monkeypatch.setenv("CHESSMENTOR_LLM_PROVIDER", "groq")
    monkeypatch.setattr(
        "core.explainer.generate_explanation",
        lambda context: "Qh5 attacks the king.",
    )

    explanation, source = explain_move_with_source(
        chess.Board(),
        "Nf3",
        "e4",
        context=LESSON_CONTEXT,
    )

    assert source == "offline"
    assert "developing your knight" in explanation
    assert "Qh5 attacks the king" not in explanation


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
