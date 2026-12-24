from __future__ import annotations

import math
from dataclasses import dataclass, asdict

import chess


PIECE_VALUE = {
    chess.PAWN: 1.0,
    chess.KNIGHT: 3.0,
    chess.BISHOP: 3.0,
    chess.ROOK: 5.0,
    chess.QUEEN: 9.0,
    chess.KING: math.inf,
}

SLIDERS = {chess.ROOK, chess.BISHOP, chess.QUEEN}

MIN_PIN_GAIN = 1.0
MIN_VALUE_GAP = 1.0
SEE_MAX_DEPTH = 30


ROOK_DIRECTIONS = [
    (0, 1), (0, -1), (1, 0), (-1, 0)
]

BISHOP_DIRECTIONS = [
    (1, 1), (1, -1), (-1, 1), (-1, -1)
]


@dataclass
class PinResult:
    attacker_sq: str
    pinned_sq: str
    rear_sq: str

    kind: str
    direction: tuple[int, int]

    expected_gain: float

    attacker_piece: str
    pinned_piece: str
    rear_piece: str

    rear_piece_undefended: bool
    higher_value_target: bool

    pinned_piece_can_capture_attacker: bool
    pinned_capture_attacker_see: float | None

    pseudo_legal_off_ray_moves: list[str]
    legal_off_ray_moves: list[str]

    is_tactical_candidate: bool
    legally_restricted_from_leaving_ray: bool

    reason: str

    def to_dict(self):
        return asdict(self)


# ---------------------------------------------------------
# GEOMETRY
# ---------------------------------------------------------

def _in_bounds(rank, file):
    return 0 <= rank <= 7 and 0 <= file <= 7


def _directions(piece_type):
    if piece_type == chess.ROOK:
        return ROOK_DIRECTIONS

    if piece_type == chess.BISHOP:
        return BISHOP_DIRECTIONS

    if piece_type == chess.QUEEN:
        return ROOK_DIRECTIONS + BISHOP_DIRECTIONS

    return []


def _on_pin_line(a, b, c):
    af, ar = chess.square_file(a), chess.square_rank(a)
    bf, br = chess.square_file(b), chess.square_rank(b)
    cf, cr = chess.square_file(c), chess.square_rank(c)

    return (
        (bf - af) * (cr - ar)
        == (br - ar) * (cf - af)
    )


# ---------------------------------------------------------
# LEGAL AND PSEUDO-LEGAL MOBILITY
# ---------------------------------------------------------

def _get_off_ray_moves(board, square, attacker, rear):
    """
    Find both pseudo-legal and legal moves of the pinned piece
    that leave the attacker-to-rear-target line.
    """

    piece = board.piece_at(square)

    if piece is None:
        return [], []

    probe = board.copy(stack=False)
    probe.turn = piece.color
    probe.ep_square = None

    from_mask = chess.BB_SQUARES[square]

    pseudo_moves = [
        move
        for move in probe.generate_pseudo_legal_moves(
            from_mask=from_mask
        )
        if not _on_pin_line(
            attacker,
            rear,
            move.to_square,
        )
    ]

    legal_moves = [
        move
        for move in probe.generate_legal_moves(
            from_mask=from_mask
        )
        if not _on_pin_line(
            attacker,
            rear,
            move.to_square,
        )
    ]

    return (
        [move.uci() for move in pseudo_moves],
        [move.uci() for move in legal_moves],
    )


# ---------------------------------------------------------
# STATIC EXCHANGE EVALUATION
# ---------------------------------------------------------

def _promotion_bonus(board, move):
    piece = board.piece_at(move.from_square)

    if (
        piece is None
        or piece.piece_type != chess.PAWN
        or move.promotion is None
    ):
        return 0.0

    return (
        PIECE_VALUE[move.promotion]
        - PIECE_VALUE[chess.PAWN]
    )


def _best_exchange_gain(board, target, depth=0):
    if depth >= SEE_MAX_DEPTH:
        return 0.0

    victim = board.piece_at(target)

    if victim is None:
        return 0.0

    best_gain = 0.0

    moves = [
        move
        for move in board.generate_legal_moves(
            to_mask=chess.BB_SQUARES[target]
        )
        if board.is_capture(move)
    ]

    for move in moves:
        immediate = PIECE_VALUE[victim.piece_type]
        immediate += _promotion_bonus(board, move)

        next_board = board.copy(stack=False)
        next_board.push(move)

        opponent_gain = _best_exchange_gain(
            next_board,
            target,
            depth + 1,
        )

        best_gain = max(
            best_gain,
            immediate - opponent_gain,
        )

    return best_gain


def static_exchange_eval_capture(
    board,
    from_square,
    target_square,
    side=None,
):
    """
    Returns the estimated net material gain of a capture
    sequence on target_square, from the capturing side's
    perspective.
    """

    if isinstance(from_square, str):
        from_square = chess.parse_square(from_square)

    if isinstance(target_square, str):
        target_square = chess.parse_square(target_square)

    attacker = board.piece_at(from_square)
    victim = board.piece_at(target_square)

    if attacker is None or victim is None:
        return -math.inf

    if attacker.color == victim.color:
        return -math.inf

    side = attacker.color if side is None else side

    if attacker.color != side:
        return -math.inf

    probe = board.copy(stack=False)
    probe.turn = side
    probe.ep_square = None

    candidates = [
        move
        for move in probe.generate_legal_moves(
            from_mask=chess.BB_SQUARES[from_square],
            to_mask=chess.BB_SQUARES[target_square],
        )
        if probe.is_capture(move)
    ]

    if not candidates:
        return -math.inf

    best = -math.inf

    for move in candidates:
        victim = probe.piece_at(target_square)

        immediate = PIECE_VALUE[victim.piece_type]
        immediate += _promotion_bonus(probe, move)

        next_board = probe.copy(stack=False)
        next_board.push(move)

        response = _best_exchange_gain(
            next_board,
            target_square,
        )

        best = max(best, immediate - response)

    return best


# ---------------------------------------------------------
# DEFENDER AND CAPTURE CHECKS
# ---------------------------------------------------------

def is_undefended(board, square, defending_side):
    return len(board.attackers(defending_side, square)) == 0


def can_slide_or_capture_on_ray(
    board,
    pinned_square,
    attacker_square,
):
    piece = board.piece_at(pinned_square)

    if piece is None:
        return False

    probe = board.copy(stack=False)
    probe.turn = piece.color
    probe.ep_square = None

    return any(
        move.from_square == pinned_square
        and move.to_square == attacker_square
        and probe.is_capture(move)
        for move in probe.legal_moves
    )


# ---------------------------------------------------------
# MAIN PIN DETECTOR
# ---------------------------------------------------------

def detect_pins(
    board: chess.Board,
    side: chess.Color,
    *,
    min_pin_gain=MIN_PIN_GAIN,
    min_value_gap=MIN_VALUE_GAP,
):
    if not isinstance(board, chess.Board):
        raise TypeError("board must be a chess.Board.")

    enemy = not side
    pins = []

    for sq_A, A in board.piece_map().items():

        if A.color != side or A.piece_type not in SLIDERS:
            continue

        for dr, df in _directions(A.piece_type):

            rank = chess.square_rank(sq_A) + dr
            file = chess.square_file(sq_A) + df

            sq_B = None
            B = None

            # Find first occupied square.
            while _in_bounds(rank, file):

                current = chess.square(file, rank)
                piece = board.piece_at(current)

                if piece is not None:
                    if piece.color == side:
                        break

                    sq_B = current
                    B = piece
                    break

                rank += dr
                file += df

            if sq_B is None or B is None:
                continue

            if B.piece_type == chess.KING:
                continue

            rank += dr
            file += df

            sq_C = None
            C = None

            # Find second occupied square.
            while _in_bounds(rank, file):

                current = chess.square(file, rank)
                piece = board.piece_at(current)

                if piece is not None:
                    if piece.color == side:
                        break

                    sq_C = current
                    C = piece
                    break

                rank += dr
                file += df

            if sq_C is None or C is None:
                continue

            # Verify the pinned piece has potential mobility
            # away from the ray.
            pseudo_off_ray, legal_off_ray = _get_off_ray_moves(
                board,
                sq_B,
                sq_A,
                sq_C,
            )

            # An alignment alone is not enough. The pin must
            # actually restrict a potential movement.
            if not pseudo_off_ray:
                continue

            direction = (dr, df)

            # Check whether B can capture A.
            b_can_capture_a = can_slide_or_capture_on_ray(
                board,
                sq_B,
                sq_A,
            )

            b_capture_see = None

            if b_can_capture_a:
                b_capture_see = static_exchange_eval_capture(
                    board,
                    sq_B,
                    sq_A,
                    enemy,
                )

            # -------------------------------------------------
            # ABSOLUTE PIN
            # -------------------------------------------------

            if C.piece_type == chess.KING:

                legally_pinned = board.is_pinned(
                    enemy,
                    sq_B,
                )

                # There must be a pseudo-legal off-ray movement,
                # but no legal off-ray movement.
                if legal_off_ray:
                    continue

                if not legally_pinned:
                    continue

                pins.append(
                    PinResult(
                        attacker_sq=chess.square_name(sq_A),
                        pinned_sq=chess.square_name(sq_B),
                        rear_sq=chess.square_name(sq_C),

                        kind="ABSOLUTE",
                        direction=direction,
                        expected_gain=math.inf,

                        attacker_piece=chess.piece_name(A.piece_type),
                        pinned_piece=chess.piece_name(B.piece_type),
                        rear_piece="king",

                        rear_piece_undefended=False,
                        higher_value_target=True,

                        pinned_piece_can_capture_attacker=b_can_capture_a,
                        pinned_capture_attacker_see=b_capture_see,

                        pseudo_legal_off_ray_moves=pseudo_off_ray,
                        legal_off_ray_moves=legal_off_ray,

                        is_tactical_candidate=True,
                        legally_restricted_from_leaving_ray=True,

                        reason=(
                            "Absolute pin: the piece has potential "
                            "off-ray moves, but legal move generation "
                            "prohibits them because its king is exposed."
                        ),
                    )
                )

                continue

            # -------------------------------------------------
            # RELATIVE PIN
            # -------------------------------------------------

            # A relative pin requires at least one genuinely
            # legal off-ray move. Otherwise the piece may simply
            # be immobilised by other pieces.
            if not legal_off_ray:
                continue

            value_B = PIECE_VALUE[B.piece_type]
            value_C = PIECE_VALUE[C.piece_type]

            higher_value = (
                value_C >= value_B + min_value_gap
            )

            undefended = is_undefended(
                board,
                sq_C,
                enemy,
            )

            if not (higher_value or undefended):
                continue

            # Test every legal off-ray move, not merely an
            # imaginary removal of B.
            exposure_gains = []

            for move_uci in legal_off_ray:

                move = chess.Move.from_uci(move_uci)

                moved_board = board.copy(stack=False)
                moved_board.turn = enemy
                moved_board.ep_square = None

                if move not in moved_board.legal_moves:
                    continue

                moved_board.push(move)

                # A move that captures A or C cannot form
                # the intended pin consequence.
                if (
                    moved_board.piece_at(sq_A) is None
                    or moved_board.piece_at(sq_C) is None
                ):
                    exposure_gains.append(-math.inf)
                    continue

                gain = static_exchange_eval_capture(
                    moved_board,
                    sq_A,
                    sq_C,
                    side,
                )

                exposure_gains.append(gain)

            if not exposure_gains:
                continue

            # Conservative rule: if the pinned piece has an
            # off-ray escape that avoids the profitable capture,
            # don't call it a tactical relative pin.
            expected_gain = min(exposure_gains)

            if expected_gain < min_pin_gain:
                continue

            # Capturing the attacker is not automatically a
            # refutation. Reject only if SEE says the capture
            # itself is materially profitable for the enemy.
            if (
                b_can_capture_a
                and b_capture_see is not None
                and b_capture_see > 0
            ):
                continue

            pins.append(
                PinResult(
                    attacker_sq=chess.square_name(sq_A),
                    pinned_sq=chess.square_name(sq_B),
                    rear_sq=chess.square_name(sq_C),

                    kind="RELATIVE",
                    direction=direction,
                    expected_gain=round(expected_gain, 2),

                    attacker_piece=chess.piece_name(A.piece_type),
                    pinned_piece=chess.piece_name(B.piece_type),
                    rear_piece=chess.piece_name(C.piece_type),

                    rear_piece_undefended=undefended,
                    higher_value_target=higher_value,

                    pinned_piece_can_capture_attacker=b_can_capture_a,
                    pinned_capture_attacker_see=b_capture_see,

                    pseudo_legal_off_ray_moves=pseudo_off_ray,
                    legal_off_ray_moves=legal_off_ray,

                    is_tactical_candidate=True,
                    legally_restricted_from_leaving_ray=False,

                    reason=(
                        f"Relative pin: all legal off-ray moves "
                        f"expose the rear target to a profitable "
                        f"capture. Conservative SEE: "
                        f"{expected_gain:.2f} pawns."
                    ),
                )
            )

    return pins
