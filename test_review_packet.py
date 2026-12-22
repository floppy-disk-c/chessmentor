import json

from core.review_packet import (
    CLASSIFICATION_CATEGORIES,
    build_review_packet,
    save_review_packet,
)


GAME_DATA = {
    "game_id": "https://www.chess.com/game/live/123",
    "white_player": "Alice",
    "black_player": "Bob",
    "me": "Alice",
    "my_colour": "White",
    "result": "1-0",
}
PGN = '[Event "Review"]\n[White "Alice"]\n[Black "Bob"]\n\n1. e4 e5 2. Nf3 *'


def _move(
    ply_index,
    move_number,
    player,
    played_move,
    classification,
    **extra,
):
    return {
        "move_id": f"M{ply_index:03d}",
        "ply_index": ply_index,
        "move_number": move_number,
        "player": player,
        "played_move": played_move,
        "classification": classification,
        "should_explain": classification == "Blunder",
        "fen": f"verified-fen-at-{ply_index}",
        **extra,
    }


def test_packet_groups_existing_classifications_and_sorts_requests():
    move_analyses = [
        _move(
            6,
            3,
            "Black",
            "Nf6",
            "Blunder",
            engine_best_move="Bc5",
            centipawn_loss=240,
            win_probability_loss=0.31,
            available_principal_variations={
                "Nf6": ["Nf6", "Nxe5"],
                "Bc5": ["Bc5", "Nf3"],
            },
        ),
        _move(2, 1, "Black", "e5", "Best", should_explain=False),
    ]

    packet = build_review_packet(
        GAME_DATA,
        PGN,
        move_analyses,
        review_id="review-123",
    )

    assert packet["game"] == {**GAME_DATA, "pgn": PGN}
    assert packet["review_id"] == "review-123"
    assert tuple(packet["move_classifications"]) == CLASSIFICATION_CATEGORIES
    assert packet["move_classifications"]["Best"] == [{
        "move_id": "M002",
        "ply_number": 2,
        "move": "1...e5",
        "player_colour": "Black",
    }]
    assert packet["move_classifications"]["Blunder"][0]["move_id"] == "M006"
    assert all(
        packet["move_classifications"][category] == []
        for category in CLASSIFICATION_CATEGORIES
        if category not in {"Best", "Blunder"}
    )
    assert [request["move_id"] for request in packet["explanation_requests"]] == [
        "M006",
    ]
    assert packet["explanation_requests"][0] == {
        "move_id": "M006",
        "ply_number": 6,
        "move": "3...Nf6",
        "player_colour": "Black",
        "classification": "Blunder",
        "explanation": "",
    }
    stockfish_move = packet["stockfish_data"][1]
    assert stockfish_move["move_id"] == "M006"
    assert stockfish_move["played_move"] == "Nf6"
    assert stockfish_move["engine_best_move"] == "Bc5"
    assert stockfish_move["centipawn_loss"] == 240
    assert stockfish_move["win_probability_loss"] == 0.31
    assert stockfish_move["position_fen"] == "verified-fen-at-6"
    assert stockfish_move["principal_variations"]["Bc5"] == ["Bc5", "Nf3"]
    assert stockfish_move["principal_variations_source"] == "Stockfish"


def test_packet_omits_unavailable_stockfish_fields_and_saves_fresh_file(
    tmp_path,
):
    move = _move(1, 1, "White", "e4", "Mistake")
    move.pop("fen")
    packet = build_review_packet(
        GAME_DATA,
        PGN,
        [move],
        review_id="fresh-review",
    )

    stockfish_move = packet["stockfish_data"][0]
    assert "engine_best_move" not in stockfish_move
    assert "centipawn_loss" not in stockfish_move
    assert "win_probability_loss" not in stockfish_move
    assert "position_fen" not in stockfish_move

    saved_path = save_review_packet(packet, tmp_path)
    assert saved_path.name == "fresh-review.json"
    assert json.loads(saved_path.read_text(encoding="utf-8")) == packet
    assert "GROQ_API_KEY" not in saved_path.read_text(encoding="utf-8")


def test_packet_preserves_every_existing_classification_category():
    moves = [
        _move(
            ply,
            (ply + 1) // 2,
            "White" if ply % 2 else "Black",
            f"move-{ply}",
            classification,
        )
        for ply, classification in enumerate(CLASSIFICATION_CATEGORIES, start=1)
    ]

    packet = build_review_packet(GAME_DATA, PGN, moves)

    for ply, category in enumerate(CLASSIFICATION_CATEGORIES, start=1):
        assert packet["move_classifications"][category][0]["move_id"] == (
            f"M{ply:03d}"
        )
