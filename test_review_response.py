import json

import pytest

from core.review_packet import build_review_packet
from core.review_response import parse_review_response


def _packet():
    game_data = {
        "game_id": "game-456",
        "white_player": "Alice",
        "black_player": "Bob",
        "me": "Alice",
        "my_colour": "White",
        "result": "1-0",
    }
    moves = [
        {
            "move_id": "M002",
            "ply_index": 2,
            "move_number": 1,
            "player": "Black",
            "played_move": "e5",
            "classification": "Mistake",
            "should_explain": True,
            "fen": "position-2",
        },
        {
            "move_id": "M005",
            "ply_index": 5,
            "move_number": 3,
            "player": "White",
            "played_move": "Bb5",
            "classification": "Blunder",
            "should_explain": True,
            "fen": "position-5",
        },
    ]
    return build_review_packet(
        game_data,
        '[Event "Review"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bb5 *',
        moves,
        review_id="parser-test",
    )


def _raw_response(payload):
    return json.dumps({
        "choices": [{
            "message": {"content": json.dumps(payload)},
        }],
    })


def test_parser_matches_ids_and_sorts_explanations_by_original_ply(tmp_path):
    packet = _packet()
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {"move_id": "M005", "explanation": "Later explanation."},
            {"move_id": "M002", "explanation": "Earlier explanation."},
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    assert parsed.missing_move_ids == []
    assert parsed.explanations == [
        {
            "move_id": "M002",
            "ply_number": 2,
            "explanation": "Earlier explanation.",
        },
        {
            "move_id": "M005",
            "ply_number": 5,
            "explanation": "Later explanation.",
        },
    ]
    assert parsed.response_path.read_text(encoding="utf-8") == raw


def test_parser_accepts_multiple_tactical_motifs(tmp_path):
    packet = _packet()
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {
                "move_id": "M005",
                "explanation": "This move creates a fork.",
                "tactical_motifs": [
                    {
                        "motif": "fork",
                        "category": "basic_attack",
                        "move": "Bb5",
                        "participants": [
                            {"piece": "bishop", "square": "b5"},
                            {"piece": "queen", "square": "d5"},
                            {"piece": "rook", "square": "h4"},
                        ],
                        "explanation": "The bishop attacks two targets.",
                        "confidence": "high",
                    },
                    {
                        "motif": "pin",
                        "category": "line_attack",
                        "move": "Bb5",
                        "participants": [
                            {"piece": "bishop", "square": "b5"},
                            {"piece": "knight", "square": "c6"},
                            {"piece": "king", "square": "e8"},
                        ],
                        "explanation": "The bishop pins a piece.",
                        "confidence": "medium",
                    },
                ],
            },
            {"move_id": "M002", "explanation": "Earlier explanation."},
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    entry = next(
        item for item in parsed.explanations
        if item["move_id"] == "M005"
    )
    assert [motif["motif"] for motif in entry["tactical_motifs"]] == [
        "fork",
        "pin",
    ]


def test_parser_accepts_missing_optional_tactical_motifs(tmp_path):
    packet = _packet()
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {"move_id": "M002", "explanation": "No motif data."},
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    assert parsed.explanations[0]["move_id"] == "M002"
    assert "tactical_motifs" not in parsed.explanations[0]


def test_malformed_motif_item_preserves_another_valid_explanation(tmp_path):
    packet = _packet()
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {"move_id": "M002", "explanation": "Valid earlier text."},
            {
                "move_id": "M005",
                "explanation": "Valid later text.",
                "tactical_motifs": "fork",
            },
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    assert [entry["move_id"] for entry in parsed.explanations] == [
        "M002",
        "M005",
    ]
    assert parsed.explanations[0]["explanation"] == "Valid earlier text."
    assert parsed.explanations[1]["explanation"] == "Valid later text."
    assert "tactical_motifs_error" in parsed.explanations[1]
    assert "tactical_motifs" not in parsed.explanations[1]


def test_valid_m002_motifs_survive_malformed_m005_motifs(tmp_path):
    packet = _packet()
    valid_motif = {
        "motif": "fork",
        "category": "basic_attack",
        "move": "e5",
        "participants": [
            {"piece": "pawn", "square": "e5"},
            {"piece": "queen", "square": "d5"},
        ],
        "explanation": "The pawn creates a fork.",
        "confidence": "high",
    }
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {
                "move_id": "M002",
                "explanation": "Valid earlier text.",
                "tactical_motifs": [valid_motif],
            },
            {
                "move_id": "M005",
                "explanation": "Valid later text.",
                "tactical_motifs": "fork",
            },
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    assert parsed.error is None
    assert len(parsed.explanations) == 2

    earlier = parsed.explanations[0]
    later = parsed.explanations[1]
    assert earlier["move_id"] == "M002"
    assert earlier["explanation"] == "Valid earlier text."
    assert earlier["tactical_motifs"] == [valid_motif]
    assert "tactical_motifs_error" not in earlier

    assert later["move_id"] == "M005"
    assert later["explanation"] == "Valid later text."
    assert "tactical_motifs" not in later
    assert "tactical_motifs_error" in later


def test_mixed_valid_and_invalid_motifs_discards_the_array(tmp_path):
    packet = _packet()
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {
                "move_id": "M005",
                "explanation": "Valid text.",
                "tactical_motifs": [
                    {
                        "motif": "fork",
                        "category": "basic_attack",
                        "move": "Bb5",
                        "participants": [
                            {"piece": "bishop", "square": "b5"},
                        ],
                        "explanation": "A fork.",
                        "confidence": "high",
                    },
                    "not-an-object",
                ],
            },
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    entry = parsed.explanations[0]
    assert entry["explanation"] == "Valid text."
    assert "tactical_motifs" not in entry
    assert "tactical_motifs_error" in entry


@pytest.mark.parametrize("motifs", [None, []])
def test_empty_or_null_tactical_motifs_are_optional(tmp_path, motifs):
    packet = _packet()
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {
                "move_id": "M005",
                "explanation": "Valid text.",
                "tactical_motifs": motifs,
            },
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    entry = parsed.explanations[0]
    assert entry["explanation"] == "Valid text."
    assert "tactical_motifs" not in entry
    assert "tactical_motifs_error" not in entry


@pytest.mark.parametrize(
    ("motifs", "message"),
    [
        ("fork", "must be an array"),
        (
            ["fork"],
            "must be a JSON object",
        ),
        (
            [{
                "motif": "fork",
                "category": "basic_attack",
                "move": "Bb5",
                "participants": [
                    {"piece": "bishop", "square": "not-a-square"},
                ],
                "explanation": "A fork.",
                "confidence": "high",
            }],
            "square is invalid",
        ),
        (
            [{
                "motif": "unknown_motif",
                "category": "basic_attack",
                "move": "Bb5",
                "participants": [
                    {"piece": "bishop", "square": "b5"},
                ],
                "explanation": "Unknown.",
                "confidence": "high",
            }],
            "unknown motif name",
        ),
        (
            [{
                "motif": "fork",
                "category": "basic_attack",
                "move": "Bb5",
                "participants": [],
                "explanation": "A fork.",
                "confidence": "high",
            }],
            "must not be empty",
        ),
        (
            [{
                "motif": "fork",
                "category": "basic_attack",
                "move": "Bb5",
                "participants": [
                    {"piece": "dragon", "square": "b5"},
                ],
                "explanation": "A fork.",
                "confidence": "high",
            }],
            "piece is invalid",
        ),
        (
            [{
                "motif": "fork",
                "category": "basic_attack",
                "move": "Bb5",
                "participants": [
                    {"piece": "bishop", "square": "b5"},
                ],
                "explanation": "A fork.",
                "confidence": "certain",
            }],
            "confidence is invalid",
        ),
    ],
)
def test_parser_preserves_explanation_for_malformed_or_unknown_tactical_motifs(
    tmp_path,
    motifs,
    message,
):
    packet = _packet()
    raw = _raw_response({
        "game_id": "game-456",
        "explanations": [
            {
                "move_id": "M005",
                "explanation": "Explanation.",
                "tactical_motifs": motifs,
            },
        ],
    })

    parsed = parse_review_response(raw, packet, tmp_path)

    assert parsed.valid
    assert parsed.error is None
    assert len(parsed.explanations) == 1
    entry = parsed.explanations[0]
    assert entry["move_id"] == "M005"
    assert entry["explanation"] == "Explanation."
    assert "tactical_motifs" not in entry
    assert message in entry["tactical_motifs_error"]


def test_parser_treats_missing_or_empty_explanations_as_missing(tmp_path):
    packet = _packet()
    parsed = parse_review_response(
        _raw_response({
            "game_id": "game-456",
            "explanations": [{
                "move_id": "M002",
                "explanation": "  ",
            }],
        }),
        packet,
        tmp_path,
    )

    assert parsed.valid
    assert parsed.explanations == []
    assert parsed.missing_move_ids == ["M002", "M005"]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("not JSON", "invalid JSON"),
        (
            _raw_response({
                "game_id": "wrong-game",
                "explanations": [],
            }),
            "game ID",
        ),
        (
            _raw_response({
                "game_id": "game-456",
                "explanations": [
                    {"move_id": "M002", "explanation": "First."},
                    {"move_id": "M002", "explanation": "Duplicate."},
                ],
            }),
            "duplicate",
        ),
        (
            _raw_response({
                "game_id": "game-456",
                "explanations": [
                    {"move_id": "M999", "explanation": "Unexpected."},
                ],
            }),
            "unexpected",
        ),
    ],
)
def test_parser_rejects_bad_json_and_invalid_identifiers(
    tmp_path,
    raw,
    message,
):
    parsed = parse_review_response(raw, _packet(), tmp_path)

    assert not parsed.valid
    assert message in parsed.error
    assert parsed.explanations == []
    assert parsed.missing_move_ids == ["M002", "M005"]
    assert parsed.response_path.read_text(encoding="utf-8") == raw


def test_parser_rejects_non_json_model_content_without_crashing(tmp_path):
    raw = json.dumps({
        "choices": [{
            "message": {"content": "```json\n{}\n```"},
        }],
    })

    parsed = parse_review_response(raw, _packet(), tmp_path)

    assert not parsed.valid
    assert "invalid JSON" in parsed.error
