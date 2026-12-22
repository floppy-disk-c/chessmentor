import json
import re
from pathlib import Path
from uuid import uuid4

from config import DATA_DIR


CLASSIFICATION_CATEGORIES = (
    "Brilliant",
    "Great",
    "Best",
    "Excellent",
    "Good",
    "Inaccuracy",
    "Mistake",
    "Blunder",
)

PACKET_DIRECTORY = DATA_DIR / "review_packets"


def _move_notation(move):
    number = move["move_number"]
    if move["player"] == "Black":
        return f"{number}...{move['played_move']}"
    return f"{number}.{move['played_move']}"


def _stockfish_record(move):
    record = {
        "move_id": move["move_id"],
        "ply_number": move["ply_index"],
        "move_number": move["move_number"],
        "player_colour": move["player"],
        "move_notation": _move_notation(move),
        "played_move": move["played_move"],
        "classification": move["classification"],
    }
    optional_fields = {
        "engine_best_move": "engine_best_move",
        "centipawn_loss": "centipawn_loss",
        "win_probability_loss": "win_probability_loss",
        "best_win_probability": "best_win_probability",
        "played_win_probability": "played_win_probability",
        "score_before": "score_before",
        "score_after": "score_after",
        "score_after_best": "score_after_best",
        "second_best_score": "second_best_score",
        "mate_loss": "mate_loss",
        "brilliant_evidence": "brilliant_evidence",
        "candidate_moves": "candidate_moves",
        "depth": "depth",
        "selection_reasons": "selection_reasons",
        "selection_priority": "selection_priority",
        "position_fen": "fen",
    }
    for destination, source in optional_fields.items():
        value = move.get(source)
        if value is not None:
            record[destination] = value
    variations = move.get("available_principal_variations")
    if variations:
        record["principal_variations"] = variations
        record["principal_variations_source"] = "Stockfish"

    return record


def validate_review_packet(packet):
    if not isinstance(packet, dict):
        raise ValueError("Review packet must be a JSON object")
    game = packet.get("game")
    required_game_fields = (
        "game_id",
        "white_player",
        "black_player",
        "me",
        "my_colour",
        "result",
        "pgn",
    )
    if not isinstance(game, dict):
        raise ValueError("Review packet is missing game data")
    for field in required_game_fields:
        value = game.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Review packet game field {field!r} is required")

    categories = packet.get("move_classifications")
    if not isinstance(categories, dict):
        raise ValueError("Review packet is missing move classifications")
    for category in CLASSIFICATION_CATEGORIES:
        if not isinstance(categories.get(category), list):
            raise ValueError(
                f"Review packet classification {category!r} must be an array"
            )

    requests = packet.get("explanation_requests")
    stockfish_data = packet.get("stockfish_data")
    if not isinstance(requests, list) or not isinstance(stockfish_data, list):
        raise ValueError("Review packet move data must be arrays")
    move_ids = [
        move.get("move_id")
        for move in stockfish_data
        if isinstance(move, dict)
    ]
    if (
        len(move_ids) != len(stockfish_data)
        or any(not isinstance(move_id, str) or not move_id for move_id in move_ids)
        or len(set(move_ids)) != len(move_ids)
    ):
        raise ValueError("Review packet Stockfish move IDs must be unique")
    available_ids = set(move_ids)
    request_ids = []
    for request in requests:
        if not isinstance(request, dict):
            raise ValueError("Each explanation request must be an object")
        for field in (
            "move_id",
            "ply_number",
            "move",
            "player_colour",
            "classification",
            "explanation",
        ):
            if field not in request:
                raise ValueError(
                    f"Explanation request is missing {field!r}"
                )
        if (
            not isinstance(request["move_id"], str)
            or not isinstance(request["move"], str)
            or not isinstance(request["player_colour"], str)
            or not isinstance(request["classification"], str)
            or not isinstance(request["explanation"], str)
            or not isinstance(request["ply_number"], int)
            or isinstance(request["ply_number"], bool)
            or request["ply_number"] < 1
        ):
            raise ValueError("Explanation request fields have invalid types")
        request_ids.append(request["move_id"])
        if request["move_id"] not in available_ids:
            raise ValueError(
                "Explanation request references an unknown move ID"
            )
    if len(set(request_ids)) != len(request_ids):
        raise ValueError("Explanation request move IDs must be unique")
    if requests != sorted(requests, key=lambda request: request["ply_number"]):
        raise ValueError("Explanation requests must be in chronological order")
    return packet


def build_review_packet(
    game_data,
    pgn_text,
    move_analyses,
    *,
    review_id=None,
):
    review_id = review_id or uuid4().hex
    if not isinstance(review_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]+",
        review_id,
    ):
        raise ValueError("Review ID must contain only letters, numbers, _ or -")

    game = {
        "game_id": str(game_data.get("game_id") or ""),
        "white_player": str(game_data.get("white_player") or ""),
        "black_player": str(game_data.get("black_player") or ""),
        "me": str(game_data.get("me") or ""),
        "my_colour": str(game_data.get("my_colour") or ""),
        "result": str(game_data.get("result") or ""),
        "pgn": pgn_text or "",
    }
    categories = {category: [] for category in CLASSIFICATION_CATEGORIES}
    other_classifications = {}
    stockfish_data = []
    explanation_requests = []
    seen_move_ids = set()

    for move in sorted(move_analyses, key=lambda item: item["ply_index"]):
        move_id = move.get("move_id")
        if not isinstance(move_id, str) or not move_id:
            raise ValueError("Every analyzed move must have a unique move ID")
        if move_id in seen_move_ids:
            raise ValueError(f"Duplicate analyzed move ID: {move_id}")
        seen_move_ids.add(move_id)

        classification = move["classification"]
        grouped_move = {
            "move_id": move_id,
            "ply_number": move["ply_index"],
            "move": _move_notation(move),
            "player_colour": move["player"],
        }
        if classification in categories:
            categories[classification].append(grouped_move)
        else:
            other_classifications.setdefault(classification, []).append(
                grouped_move
            )

        stockfish_data.append(_stockfish_record(move))
        if move.get("should_explain"):
            explanation_requests.append({
                "move_id": move_id,
                "ply_number": move["ply_index"],
                "move": _move_notation(move),
                "player_colour": move["player"],
                "classification": classification,
                "explanation": "",
            })

    packet = {
        "review_id": review_id,
        "game": game,
        "move_classifications": categories,
        "stockfish_data": stockfish_data,
        "explanation_requests": explanation_requests,
    }
    if other_classifications:
        packet["other_classifications"] = other_classifications
    return validate_review_packet(packet)


def save_review_packet(packet, directory=None):
    validate_review_packet(packet)
    review_id = packet.get("review_id")
    if not isinstance(review_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]+",
        review_id,
    ):
        raise ValueError("Review packet has an invalid review ID")

    output_directory = Path(directory) if directory else PACKET_DIRECTORY
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / f"{review_id}.json"
    with output_path.open("x", encoding="utf-8") as packet_file:
        json.dump(packet, packet_file, ensure_ascii=False, indent=2)
        packet_file.write("\n")
    return output_path
