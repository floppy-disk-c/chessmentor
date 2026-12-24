"""
Stockfish integration for ChessMentor pin detection.

Uses the shared tactical outcome evaluator.
Does not implement a separate profitability system.
"""

import chess

from core.tactical_detection.tactical_outcome import (
    evaluate_tactical_outcome,
)


def evaluate_pin_after_move(
    board,
    move,
    pin,
    engine,
    *,
    multipv=5,
    candidate_depth=16,
    branch_depth=32,
    max_plies=64,
    resolution_grace=2,
    defense_margin_cp=50,
    min_gain_threshold=0.0,
):
    """
    Evaluate a pin created by a candidate move.

    board:
        Position before the solver's move.

    move:
        Solver move in UCI, SAN or chess.Move format.

    pin:
        PinResult returned by detect_pins() after the move.

    engine:
        Running Stockfish engine.
    """

    if isinstance(move, str):
        try:
            move = chess.Move.from_uci(move)
        except ValueError:
            move = board.parse_san(move)

    if move not in board.legal_moves:
        raise ValueError(f"Illegal move: {move}")

    after = board.copy(stack=False)
    after.push(move)

    attacker_sq = chess.parse_square(pin.attacker_sq)
    pinned_sq = chess.parse_square(pin.pinned_sq)
    rear_sq = chess.parse_square(pin.rear_sq)

    attacker = after.piece_at(attacker_sq)
    pinned = after.piece_at(pinned_sq)
    rear = after.piece_at(rear_sq)

    if attacker is None or pinned is None or rear is None:
        raise ValueError("A pin participant is missing after the move.")

    side = board.turn

    if attacker.color != side:
        raise ValueError("Pinning piece belongs to the wrong side.")

    if pinned.color != (not side) or rear.color != (not side):
        raise ValueError("Pinned piece and rear target must be enemies.")

    if pinned_sq not in after.attacks(attacker_sq):
        raise ValueError("The pinning piece does not attack the pinned piece.")

    # Verify that B is the only occupied square between A and C.
    between = chess.between(attacker_sq, rear_sq)

    if pinned_sq not in chess.scan_forward(between):
        raise ValueError("Pinned piece is not between attacker and rear target.")

    for square in chess.scan_forward(between):
        if square == pinned_sq:
            continue

        if after.piece_at(square) is not None:
            raise ValueError("Another piece obstructs the pinning ray.")

    return evaluate_tactical_outcome(
        board=board,
        move=move,
        attacker_squares=[pin.attacker_sq],

        # Track both the pinned piece and the rear target.
        target_squares=[
            pin.pinned_sq,
            pin.rear_sq,
        ],

        engine=engine,
        multipv=multipv,
        candidate_depth=candidate_depth,
        branch_depth=branch_depth,
        max_plies=max_plies,
        resolution_grace=resolution_grace,
        defense_margin_cp=defense_margin_cp,
        min_gain_threshold=min_gain_threshold,
    )
