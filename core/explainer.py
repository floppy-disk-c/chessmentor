import logging

import chess

from core.llm_explainer import (
    explanation_is_consistent,
    generate_explanation,
    is_llm_enabled,
)

LOGGER = logging.getLogger(__name__)


def explain_move(
    board,
    recommended_move,
    engine_best_move,
    *,
    context=None
):
    if is_llm_enabled() and context is not None:
        explanation = generate_explanation(context)
        if explanation:
            if explanation_is_consistent(explanation, context):
                if recommended_move == engine_best_move:
                    return (
                        f"{explanation} ChessMentor's recommendation, "
                        f"{recommended_move}, is also Stockfish's best move."
                    )
                return (
                    f"{explanation} ChessMentor recommends "
                    f"{recommended_move}; Stockfish's strongest candidate "
                    f"is {engine_best_move}."
                )
            LOGGER.warning(
                "LLM explanation contradicted lesson data; "
                "using rule-based explanation"
            )

    move = board.parse_san(recommended_move)

    piece = board.piece_at(move.from_square)

    piece_name = chess.piece_name(piece.piece_type)

    explanations = []

    # Explain development
    if piece.piece_type in (chess.KNIGHT, chess.BISHOP):

        if board.fullmove_number <= 15:
            explanations.append(
                f"You are developing your {piece_name}. "
                "Developing pieces helps you control more squares "
                "and prepares your army for the middlegame."
            )

    # Explain castling
    if board.is_castling(move):
        explanations.append(
            "You are castling. This improves your king's safety "
            "and helps connect your rooks."
        )

    # Explain central pawn moves
    if piece.piece_type == chess.PAWN:

        destination_file = chess.square_file(move.to_square)

        if destination_file in (3, 4):
            explanations.append(
                "This pawn move influences the centre. "
                "Central control gives your pieces more space "
                "and useful squares."
            )

    # Explain captures
    if board.is_capture(move):
        explanations.append(
            "This move captures an opponent's piece or pawn. "
            "Always consider what can capture your piece in return."
        )

    if not explanations:
        explanations.append(
            "This move improves your position. "
            "Look for how it affects your pieces and your opponent's plans."
        )

    explanation = " ".join(explanations)

    played_move = (context or {}).get("played_move")
    if played_move and played_move != recommended_move:
        explanation = f"You played {played_move}. {explanation}"

    if recommended_move == engine_best_move:
        explanation += (
            " This is also Stockfish's strongest candidate move."
        )
    else:
        explanation += (
            f" Stockfish's strongest candidate is {engine_best_move}, "
            "but this alternative is within our coaching evaluation threshold."
        )

    return explanation