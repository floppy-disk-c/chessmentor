"""
Stockfish integration for ChessMentor pin detection.

Uses the shared tactical outcome evaluator.
Does not implement a separate profitability system.
"""

import chess

from core.tactical_detection.pin_detector import detect_pins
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


def evaluate_pin_exploitation(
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
    """Evaluate a move that adds a second attacker to an existing pin."""
    if not isinstance(board, chess.Board):
        raise TypeError("board must be a chess.Board.")

    if isinstance(move, str):
        try:
            move = chess.Move.from_uci(move)
        except ValueError:
            move = board.parse_san(move)

    try:
        attacker_sq = chess.parse_square(pin.attacker_sq)
        pinned_sq = chess.parse_square(pin.pinned_sq)
        rear_sq = chess.parse_square(pin.rear_sq)
        kind = pin.kind
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("A valid detected pin is required.") from exc

    side = board.turn
    pin_id = (attacker_sq, pinned_sq, rear_sq, kind)
    if not any(
        (
            chess.parse_square(detected.attacker_sq),
            chess.parse_square(detected.pinned_sq),
            chess.parse_square(detected.rear_sq),
            detected.kind,
        ) == pin_id
        for detected in detect_pins(board, side)
    ):
        raise ValueError("The supplied pin does not exist before the move.")

    if move not in board.legal_moves:
        raise ValueError(f"Illegal move: {move}")

    if move.from_square == attacker_sq:
        raise ValueError("Moving the pinning piece is unsupported.")

    capture_sq = move.to_square
    if board.is_en_passant(move):
        capture_sq += -8 if side == chess.WHITE else 8
    if board.is_capture(move) and capture_sq in {
        attacker_sq,
        pinned_sq,
        rear_sq,
    }:
        raise ValueError("Capturing a pin participant is unsupported.")

    before_a = board.piece_at(attacker_sq)
    before_b = board.piece_at(pinned_sq)
    before_c = board.piece_at(rear_sq)
    if before_a is None or before_b is None or before_c is None:
        raise ValueError("A pin participant is missing before the move.")

    after = board.copy(stack=False)
    after.push(move)

    attacker = after.piece_at(attacker_sq)
    pinned = after.piece_at(pinned_sq)
    rear = after.piece_at(rear_sq)
    if attacker is None or pinned is None or rear is None:
        raise ValueError("A pin participant is missing after the move.")
    if (
        attacker != before_a
        or pinned != before_b
        or rear != before_c
        or attacker.color != side
        or pinned.color != (not side)
        or rear.color != (not side)
    ):
        raise ValueError("Pin participants must remain on their original squares.")

    between = chess.between(attacker_sq, rear_sq)
    if (
        attacker.piece_type not in {
            chess.ROOK,
            chess.BISHOP,
            chess.QUEEN,
        }
        or pinned_sq not in chess.scan_forward(between)
        or pinned_sq not in after.attacks(attacker_sq)
        or any(
            square != pinned_sq and after.piece_at(square) is not None
            for square in chess.scan_forward(between)
        )
    ):
        raise ValueError("The move destroys the existing pin geometry.")

    if kind == "ABSOLUTE":
        if (
            rear.piece_type != chess.KING
            or not after.is_pinned(not side, pinned_sq)
        ):
            raise ValueError("The absolute pin no longer exists after the move.")
    elif kind == "RELATIVE":
        if rear.piece_type == chess.KING:
            raise ValueError("The relative pin no longer exists after the move.")
    else:
        raise ValueError(f"Unsupported pin kind: {kind}")

    if not any(
        (
            chess.parse_square(detected.attacker_sq),
            chess.parse_square(detected.pinned_sq),
            chess.parse_square(detected.rear_sq),
            detected.kind,
        ) == pin_id
        for detected in detect_pins(after, side)
    ):
        raise ValueError(
            "The original pin classification no longer exists after the move."
        )

    exploiting_sq = move.to_square
    exploiting_piece = after.piece_at(exploiting_sq)
    if exploiting_piece is None or exploiting_piece.color != side:
        raise ValueError("The exploiting piece must be friendly after the move.")
    if exploiting_sq == attacker_sq:
        raise ValueError("Using the pinning piece as the exploiter is unsupported.")
    if pinned_sq in board.attacks(move.from_square):
        raise ValueError("The exploiting piece already attacked the pinned piece.")
    if pinned_sq not in after.attacks(exploiting_sq):
        raise ValueError("The candidate move does not newly attack the pinned piece.")

    # Geometric attacks by a pinned piece do not create a legal capture threat.
    probe = after.copy(stack=False)
    probe.turn = side
    probe.ep_square = None
    legal_capture = any(
        probe.is_capture(candidate)
        for candidate in probe.generate_legal_moves(
            from_mask=chess.BB_SQUARES[exploiting_sq],
            to_mask=chess.BB_SQUARES[pinned_sq],
        )
    )
    if not legal_capture:
        raise ValueError(
            "The exploiting piece cannot legally capture the pinned piece."
        )

    outcome = evaluate_tactical_outcome(
        board=board,
        move=move,
        attacker_squares=[
            chess.square_name(attacker_sq),
            chess.square_name(exploiting_sq),
        ],
        target_squares=[
            chess.square_name(pinned_sq),
            chess.square_name(rear_sq),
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

    if outcome.is_profitable is True and outcome.is_acceptable is True:
        material_fields = (
            outcome.net_material_gain,
            outcome.participant_material_delta,
            outcome.global_material_delta,
        )

        if all(value is None for value in material_fields):
            if not outcome.branches:
                # The shared evaluator reports an immediate mate this way.
                return outcome

            scored_branches = [
                branch
                for branch in outcome.branches
                if branch.engine_score_cp is not None
            ]
            if not scored_branches:
                raise ValueError(
                    "The terminal win has no scored defensive branches."
                )

            strongest_defense_score = min(
                branch.engine_score_cp for branch in scored_branches
            )
            competitive_branches = [
                branch
                for branch in scored_branches
                if branch.engine_score_cp
                <= strongest_defense_score + defense_margin_cp
            ]
            if (
                len(competitive_branches) == outcome.competitive_branches
                and competitive_branches
                and all(
                    branch.terminal_result == "CHECKMATE_WIN"
                    for branch in competitive_branches
                )
            ):
                return outcome

            raise ValueError(
                "The profitable outcome has neither material attribution "
                "nor a confirmed terminal win."
            )

        if any(value is None or value <= 0 for value in material_fields):
            raise ValueError(
                "The profitable material outcome is missing positive "
                "global and participant material results."
            )

        scored_branches = [
            branch
            for branch in outcome.branches
            if branch.engine_score_cp is not None
        ]
        if not scored_branches:
            raise ValueError(
                "The profitable outcome has no scored defensive branches."
            )

        strongest_defense_score = min(
            branch.engine_score_cp for branch in scored_branches
        )
        competitive_branches = [
            branch
            for branch in scored_branches
            if branch.engine_score_cp
            <= strongest_defense_score + defense_margin_cp
        ]
        if len(competitive_branches) != outcome.competitive_branches:
            raise ValueError(
                "The profitable outcome's competitive branches "
                "cannot be identified."
            )

        material_branches = [
            branch
            for branch in competitive_branches
            if branch.terminal_result != "CHECKMATE_WIN"
        ]
        if not material_branches:
            return outcome

        attacking_color = "white" if side == chess.WHITE else "black"
        defending_color = "black" if side == chess.WHITE else "white"

        for branch in material_branches:
            if (
                branch.conservative_net_gain is None
                or branch.conservative_net_gain <= 0
                or branch.participant_material_delta is None
                or branch.participant_material_delta <= 0
                or branch.global_material_delta is None
                or branch.global_material_delta <= 0
            ):
                raise ValueError(
                    "A competitive material branch does not support "
                    "a profitable pin outcome."
                )

            target_gain = 0.0
            for capture in branch.captured_targets:
                value = capture.get("captured_value")
                captured_by = capture.get("captured_by")
                if value is None or captured_by is None:
                    raise ValueError(
                        "A target capture has incomplete participant attribution."
                    )
                if captured_by == attacking_color:
                    target_gain += value

            attacker_loss = 0.0
            for capture in branch.lost_attackers:
                value = capture.get("captured_value")
                captured_by = capture.get("captured_by")
                if value is None or captured_by is None:
                    raise ValueError(
                        "An attacker loss has incomplete participant attribution."
                    )
                if captured_by == defending_color:
                    attacker_loss += value

            if target_gain - attacker_loss <= 0:
                raise ValueError(
                    "A competitive material branch has no positive net gain "
                    "from capturing B or C after losses of A or D."
                )

    return outcome
