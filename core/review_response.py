import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from config import DATA_DIR
from core.review_packet import validate_review_packet


LOGGER = logging.getLogger(__name__)
RESPONSE_DIRECTORY = DATA_DIR / "review_responses"


@dataclass
class ParsedReviewResponse:
    explanations: List[Dict[str, object]]
    missing_move_ids: List[str]
    error: Optional[str] = None
    response_path: Optional[Path] = None

    @property
    def valid(self):
        return self.error is None


def _save_raw_response(raw_response, review_id, directory):
    if not isinstance(raw_response, str):
        return None
    if not isinstance(review_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]+",
        review_id,
    ):
        raise ValueError("Review packet has an invalid review ID")

    output_directory = Path(directory) if directory else RESPONSE_DIRECTORY
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / f"{review_id}.json"
    with output_path.open("x", encoding="utf-8") as response_file:
        response_file.write(raw_response)
    return output_path


def _invalid_response(message, requested_ids, response_path):
    LOGGER.warning("Rejected game explanation response: %s", message)
    return ParsedReviewResponse(
        explanations=[],
        missing_move_ids=list(requested_ids),
        error=message,
        response_path=response_path,
    )


ALLOWED_TACTICAL_MOTIFS = {
    "fork",
    "pin",
    "skewer",
    "discovered_attack",
    "double_attack",
    "deflection",
    "sacrifice",
    "mating_combination",
    "mate",
    "zwischenzug",
    "overload",
    "removal_of_defender",
    "x_ray_attack",
    "decoy",
    "battery",
    "pawn_break",
}

TACTICAL_PARTICLE_PIECES = {
    "pawn",
    "knight",
    "bishop",
    "rook",
    "queen",
    "king",
}

TACTICAL_CONFIDENCES = {"low", "medium", "high"}


def _validate_tactical_motifs(value):
    if not isinstance(value, list):
        raise ValueError("tactical_motifs must be an array")

    validated = []
    for index, motif in enumerate(value):
        if not isinstance(motif, dict):
            raise ValueError(
                f"tactical_motifs[{index}] must be a JSON object"
            )

        required_strings = ("motif", "category", "move", "explanation")
        for field in required_strings:
            field_value = motif.get(field)
            if not isinstance(field_value, str) or not field_value.strip():
                raise ValueError(
                    f"tactical_motifs[{index}].{field} must be a non-empty string"
                )

        motif_name = motif["motif"].strip()
        if motif_name not in ALLOWED_TACTICAL_MOTIFS:
            raise ValueError(
                f"tactical_motifs[{index}] has unknown motif name "
                f"{motif_name!r}"
            )

        participants = motif.get("participants")
        if not isinstance(participants, list):
            raise ValueError(
                f"tactical_motifs[{index}].participants must be an array"
            )
        if not participants:
            raise ValueError(
                f"tactical_motifs[{index}].participants must not be empty"
            )

        validated_participants = []
        for participant_index, participant in enumerate(participants):
            if not isinstance(participant, dict):
                raise ValueError(
                    f"tactical_motifs[{index}].participants"
                    f"[{participant_index}] must be a JSON object"
                )
            piece = participant.get("piece")
            square = participant.get("square")
            if (
                not isinstance(piece, str)
                or piece not in TACTICAL_PARTICLE_PIECES
            ):
                raise ValueError(
                    f"tactical_motifs[{index}].participants"
                    f"[{participant_index}].piece is invalid"
                )
            if (
                not isinstance(square, str)
                or not re.fullmatch(r"[a-h][1-8]", square)
            ):
                raise ValueError(
                    f"tactical_motifs[{index}].participants"
                    f"[{participant_index}].square is invalid"
                )
            validated_participants.append({
                "piece": piece,
                "square": square,
            })

        confidence = motif.get("confidence")
        if (
            not isinstance(confidence, str)
            or confidence not in TACTICAL_CONFIDENCES
        ):
            raise ValueError(
                f"tactical_motifs[{index}].confidence is invalid"
            )

        validated.append({
            "motif": motif_name,
            "category": motif["category"].strip(),
            "move": motif["move"].strip(),
            "participants": validated_participants,
            "explanation": motif["explanation"].strip(),
            "confidence": confidence,
        })
    return validated


def _model_payload(provider_payload):
    if (
        isinstance(provider_payload, dict)
        and "game_id" in provider_payload
        and "explanations" in provider_payload
    ):
        return provider_payload

    choices = (
        provider_payload.get("choices")
        if isinstance(provider_payload, dict)
        else None
    )
    first_choice = (
        choices[0]
        if isinstance(choices, list) and choices
        else None
    )
    message = (
        first_choice.get("message")
        if isinstance(first_choice, dict)
        else None
    )
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ValueError("Groq response has no JSON message content")
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as error:
        raise ValueError("Groq explanation content is invalid JSON") from error
    if not isinstance(payload, dict):
        raise ValueError("Groq explanation content must be a JSON object")
    return payload


def parse_review_response(raw_response, packet, directory=None):
    validate_review_packet(packet)
    requested = packet["explanation_requests"]
    requested_by_id = {
        request["move_id"]: request
        for request in requested
    }
    requested_ids = list(requested_by_id)
    response_path = _save_raw_response(
        raw_response,
        packet["review_id"],
        directory,
    )

    if not isinstance(raw_response, str) or not raw_response.strip():
        return _invalid_response(
            "Groq returned no response content",
            requested_ids,
            response_path,
        )
    try:
        provider_payload = json.loads(raw_response)
        payload = _model_payload(provider_payload)
    except json.JSONDecodeError:
        return _invalid_response(
            "Groq response is invalid JSON",
            requested_ids,
            response_path,
        )
    except ValueError as error:
        return _invalid_response(str(error), requested_ids, response_path)

    expected_game_id = packet["game"]["game_id"]
    if payload.get("game_id") != expected_game_id:
        return _invalid_response(
            "Groq response game ID does not match the request",
            requested_ids,
            response_path,
        )

    returned = payload.get("explanations")
    if not isinstance(returned, list):
        return _invalid_response(
            "Groq response explanations must be an array",
            requested_ids,
            response_path,
        )

    seen_ids = set()
    parsed = []
    for item in returned:
        if not isinstance(item, dict):
            return _invalid_response(
                "Each Groq explanation must be an object",
                requested_ids,
                response_path,
            )
        move_id = item.get("move_id")
        if not isinstance(move_id, str):
            return _invalid_response(
                "Groq explanation is missing a string move ID",
                requested_ids,
                response_path,
            )
        if move_id in seen_ids:
            return _invalid_response(
                f"Groq returned duplicate move ID {move_id!r}",
                requested_ids,
                response_path,
            )
        seen_ids.add(move_id)
        if move_id not in requested_by_id:
            return _invalid_response(
                f"Groq returned unexpected move ID {move_id!r}",
                requested_ids,
                response_path,
            )

        explanation = item.get("explanation")
        if not isinstance(explanation, str) or not explanation.strip():
            continue
        request = requested_by_id[move_id]
        parsed_item = {
            "move_id": move_id,
            "ply_number": request["ply_number"],
            "explanation": explanation.strip(),
        }
        if "tactical_motifs" in item:
            tactical_motifs_value = item.get("tactical_motifs")
            if tactical_motifs_value is not None:
                try:
                    tactical_motifs = _validate_tactical_motifs(
                        tactical_motifs_value
                    )
                    if tactical_motifs:
                        parsed_item["tactical_motifs"] = tactical_motifs
                except ValueError as error:
                    parsed_item["tactical_motifs_error"] = str(error)
        parsed.append(parsed_item)

    parsed.sort(key=lambda explanation: explanation["ply_number"])
    present_ids = {explanation["move_id"] for explanation in parsed}
    missing_ids = [
        move_id
        for move_id in requested_ids
        if move_id not in present_ids
    ]
    if missing_ids:
        LOGGER.warning(
            "Groq response omitted explanations for move IDs: %s",
            ", ".join(missing_ids),
        )
    return ParsedReviewResponse(
        explanations=parsed,
        missing_move_ids=missing_ids,
        response_path=response_path,
    )
