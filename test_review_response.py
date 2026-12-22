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
