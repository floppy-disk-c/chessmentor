"""
ChessMentor Fork Detector

Detects:
    - Absolute forks: attacks include the enemy king.
    - Relative forks: attacks exclude the enemy king.
    - Multi-target forks: attacks include three or more enemy pieces.

Separates geometric recognition from profitability evaluation.

Dependencies:
    python-chess

Profitability:
    Optional Stockfish engine through python-chess.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional
import math

import chess
import chess.engine

from core.tactical_detection.tactical_outcome import evaluate_tactical_outcome


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

PIECE_VALUE = {
    chess.PAWN: 1.0,
    chess.KNIGHT: 3.0,
    chess.BISHOP: 3.0,
    chess.ROOK: 5.0,
    chess.QUEEN: 9.0,
    chess.KING: math.inf,
}

MIN_GAIN_THRESHOLD = 0.0

# Pawn targets are still recognised geometrically.
# This setting only controls whether they count towards
# the profitability assessment.
ALLOW_PAWN_TARGETS = True

DEFAULT_ENGINE_DEPTH = 14
MAX_PV_PLIES = 8


# ---------------------------------------------------------
# RESULT STRUCTURES
# ---------------------------------------------------------

@dataclass
class ForkTarget:
    square: str
    piece: str
    piece_symbol: str
    value: Optional[float]
    is_king: bool
    defenders: int
    legal_capture_if_side_moved_now: bool


@dataclass
class ForkResult:
    is_fork: bool = False
    kind: Optional[str] = None

    attacker_square: Optional[str] = None
    attacker_piece: Optional[str] = None
    attacker_is_pinned: Optional[bool] = None

    targets: list[ForkTarget] = field(default_factory=list)

    # None means profitability was not evaluated.
    is_profitable: Optional[bool] = None

    # This is an estimate, not a mathematically guaranteed gain.
    estimated_net_gain: Optional[float] = None

    engine_score_pawns: Optional[float] = None

    best_defense_uci: Optional[str] = None
    best_defense_san: Optional[str] = None

    reason: str = ""

    # Shared tactical outcome evaluator results.
    outcome_status: Optional[str] = None
    is_acceptable: Optional[bool] = None
    global_material_delta: Optional[float] = None
    participant_material_delta: Optional[float] = None
    branches_examined: int = 0

    def to_dict(self):
        """Return a JSON-friendly representation."""
        result = asdict(self)
        return result


# ---------------------------------------------------------
# HELPER FUNCTIONS
# ---------------------------------------------------------

def _parse_move(
    board: chess.Board,
    move: chess.Move | str,
) -> chess.Move:

    if isinstance(move, chess.Move):
        return move

    try:
        return chess.Move.from_uci(move)
    except ValueError:
        try:
            return board.parse_san(move)
        except ValueError as exc:
            raise ValueError(
                f"Invalid UCI or SAN move: {move}"
            ) from exc


def _legal_capture_if_side_moved_now(
    board: chess.Board,
    attacker_square: chess.Square,
    target_square: chess.Square,
    side: chess.Color,
) -> bool:
    """
    Tests whether the attacker could legally capture the target
    if its side were allowed to move immediately.

    This is a legality diagnostic, not a prediction that the
    opponent will actually allow that move.
    """

    probe = board.copy(stack=False)
    probe.turn = side

    attacker = probe.piece_at(attacker_square)

    if attacker is None:
        return False

    candidates = [
        chess.Move(attacker_square, target_square)
    ]

    # A pawn capturing onto its promotion rank must promote.
    if (
        attacker.piece_type == chess.PAWN
        and chess.square_rank(target_square) in (0, 7)
    ):
        candidates = [
            chess.Move(
                attacker_square,
                target_square,
                promotion=promotion,
            )
            for promotion in (
                chess.QUEEN,
                chess.ROOK,
                chess.BISHOP,
                chess.KNIGHT,
            )
        ]

    return any(candidate in probe.legal_moves for candidate in candidates)


def _material_balance(
    board: chess.Board,
    side: chess.Color,
) -> float:
    """
    Material balance from the specified side's perspective.
    Kings are excluded from material calculations.
    """

    balance = 0.0

    for piece in board.piece_map().values():

        if piece.piece_type == chess.KING:
            continue

        value = PIECE_VALUE[piece.piece_type]

        if piece.color == side:
            balance += value
        else:
            balance -= value

    return balance


# ---------------------------------------------------------
# PROFITABILITY EVALUATION
# ---------------------------------------------------------

def _evaluate_profitability(
    original_board: chess.Board,
    position_after_fork: chess.Board,
    side: chess.Color,
    engine,
    depth: int,
    min_gain_threshold: float,
):
    """
    Uses Stockfish to examine the opponent's best defensive
    continuation.

    Estimates material change along Stockfish's principal
    variation.

    Important:
        A principal variation is an engine estimate, not a
        formal proof that no alternative defence exists.
    """

    # A checkmate is an immediately successful tactical outcome.
    # No material-gain calculation or engine continuation is needed.
    if position_after_fork.is_checkmate():
        return {
            "is_profitable": True,
            "estimated_net_gain": None,
            "engine_score_pawns": None,
            "best_defense_uci": None,
            "best_defense_san": None,
            "reason": "The candidate move delivers immediate checkmate.",
        }

    if engine is None:
        return {
            "is_profitable": None,
            "estimated_net_gain": None,
            "engine_score_pawns": None,
            "best_defense_uci": None,
            "best_defense_san": None,
            "reason": (
                "Geometric fork detected. "
                "Profitability not evaluated because no engine was supplied."
            ),
        }

    try:
        info = engine.analyse(
            position_after_fork,
            chess.engine.Limit(depth=depth),
        )

        score = info["score"].pov(side)
        mate_distance = score.mate()

        pv = info.get("pv", [])

        best_defense_uci = None
        best_defense_san = None

        if pv:
            best_defense_uci = pv[0].uci()

            if pv[0] in position_after_fork.legal_moves:
                best_defense_san = position_after_fork.san(pv[0])

        # Handle forced mates separately.
        if mate_distance is not None:

            if mate_distance > 0:
                return {
                    "is_profitable": True,
                    "estimated_net_gain": 99.0,
                    "engine_score_pawns": None,
                    "best_defense_uci": best_defense_uci,
                    "best_defense_san": best_defense_san,
                    "reason": "Stockfish reports a forced mate for the attacking side.",
                }

            if mate_distance < 0:
                return {
                    "is_profitable": False,
                    "estimated_net_gain": -99.0,
                    "engine_score_pawns": None,
                    "best_defense_uci": best_defense_uci,
                    "best_defense_san": best_defense_san,
                    "reason": "Stockfish reports a forced mate against the attacking side.",
                }

        engine_score = score.score(mate_score=100000) / 100.0

        # Replay the engine's principal variation.
        pv_board = position_after_fork.copy(stack=False)

        applied_plies = 0

        for pv_move in pv[:MAX_PV_PLIES]:

            if pv_move not in pv_board.legal_moves:
                break

            pv_board.push(pv_move)
            applied_plies += 1

        if applied_plies < 2:
            return {
                "is_profitable": None,
                "estimated_net_gain": None,
                "engine_score_pawns": engine_score,
                "best_defense_uci": best_defense_uci,
                "best_defense_san": best_defense_san,
                "reason": "Engine principal variation was too short for a reliable estimate.",
            }

        gain = (
            _material_balance(pv_board, side)
            - _material_balance(original_board, side)
        )

        profitable = gain >= min_gain_threshold

        return {
            "is_profitable": profitable,
            "estimated_net_gain": round(gain, 2),
            "engine_score_pawns": round(engine_score, 2),
            "best_defense_uci": best_defense_uci,
            "best_defense_san": best_defense_san,
            "reason": (
                f"Principal variation material estimate: {gain:+.2f} pawns "
                f"after {applied_plies} plies. "
                f"Required gain: {min_gain_threshold:.2f}."
            ),
        }

    except Exception as exc:
        return {
            "is_profitable": None,
            "estimated_net_gain": None,
            "engine_score_pawns": None,
            "best_defense_uci": None,
            "best_defense_san": None,
            "reason": f"Stockfish analysis failed: {exc}",
        }


# ---------------------------------------------------------
# MAIN FORK DETECTOR
# ---------------------------------------------------------

def detect_fork(
    board: chess.Board,
    move: chess.Move | str,
    side: Optional[chess.Color] = None,
    *,
    engine=None,
    depth: int = DEFAULT_ENGINE_DEPTH,
    min_gain_threshold: float = MIN_GAIN_THRESHOLD,
    allow_pawn_targets: bool = ALLOW_PAWN_TARGETS,
) -> ForkResult:
    """
    Detects a fork created by a candidate move.

    Parameters
    ----------
    board:
        Position BEFORE the candidate move.

    move:
        Candidate move in UCI, SAN, or chess.Move format.

    side:
        Attacking side. Defaults to board.turn.

    engine:
        Optional already-running python-chess engine.

    depth:
        Stockfish analysis depth used for profitability.

    min_gain_threshold:
        Minimum estimated net material gain in pawns.

    allow_pawn_targets:
        Whether pawn targets count towards the profitability
        test. Does not affect geometric recognition.

    Returns
    -------
    ForkResult
    """

    if not isinstance(board, chess.Board):
        raise TypeError("board must be a chess.Board instance.")

    side = board.turn if side is None else side
    enemy = not side

    if side != board.turn:
        raise ValueError(
            "The specified attacking side must be the side to move."
        )

    move = _parse_move(board, move)

    if move not in board.legal_moves:
        raise ValueError(
            f"Candidate move is illegal: {move.uci()}"
        )

    original_board = board.copy(stack=False)

    # Apply the candidate move.
    next_board = board.copy(stack=False)
    next_board.push(move)

    attacker = next_board.piece_at(move.to_square)

    if attacker is None or attacker.color != side:
        return ForkResult(
            is_fork=False,
            reason="No attacking piece found on the move's destination square.",
        )

    # -----------------------------------------------------
    # 1. GEOMETRIC DETECTION
    # -----------------------------------------------------

    attacked_squares = next_board.attacks(move.to_square)

    targets = []

    for square in sorted(attacked_squares):

        target_piece = next_board.piece_at(square)

        if target_piece is None:
            continue

        if target_piece.color != enemy:
            continue

        defenders = len(
            next_board.attackers(enemy, square)
        )

        legal_capture = _legal_capture_if_side_moved_now(
            next_board,
            move.to_square,
            square,
            side,
        )

        value = (
            None
            if target_piece.piece_type == chess.KING
            else PIECE_VALUE[target_piece.piece_type]
        )

        targets.append(
            ForkTarget(
                square=chess.square_name(square),
                piece=chess.piece_name(target_piece.piece_type),
                piece_symbol=target_piece.symbol(),
                value=value,
                is_king=target_piece.piece_type == chess.KING,
                defenders=defenders,
                legal_capture_if_side_moved_now=legal_capture,
            )
        )

    # Fewer than two enemy targets means no geometric fork.
    if len(targets) < 2:
        return ForkResult(
            is_fork=False,
            attacker_square=chess.square_name(move.to_square),
            attacker_piece=chess.piece_name(attacker.piece_type),
            reason="Fewer than two enemy pieces attacked.",
        )

    # -----------------------------------------------------
    # 2. CLASSIFICATION
    # -----------------------------------------------------

    has_king = any(target.is_king for target in targets)

    kind = "ABSOLUTE" if has_king else "RELATIVE"

    attacker_is_pinned = next_board.is_pinned(
        side,
        move.to_square,
    )

    result = ForkResult(
        is_fork=True,
        kind=kind,
        attacker_square=chess.square_name(move.to_square),
        attacker_piece=chess.piece_name(attacker.piece_type),
        attacker_is_pinned=attacker_is_pinned,
        targets=targets,
    )

    # -----------------------------------------------------
    # 3. PROFITABILITY ELIGIBILITY
    # -----------------------------------------------------

    eligible_targets = [
        target
        for target in targets
        if not target.is_king
        and (
            allow_pawn_targets
            or target.piece != "pawn"
        )
    ]

    # An absolute fork needs at least one eligible non-king
    # target in addition to the king.
    #
    # A relative fork needs at least two eligible targets.
    required_targets = 1 if kind == "ABSOLUTE" else 2

    if len(eligible_targets) < required_targets:
        result.reason = (
            f"{kind.title()} fork geometrically detected, "
            "but there are insufficient eligible targets "
            "for the profitability assessment."
        )
        return result

    # -----------------------------------------------------
    # 4. SHARED TACTICAL OUTCOME EVALUATION
    # -----------------------------------------------------

    if engine is None:
        result.outcome_status = "NOT_EVALUATED"
        result.reason = (
            "Geometric fork detected. "
            "Profitability was not evaluated because no engine was supplied."
        )
        return result

    outcome = evaluate_tactical_outcome(
        board=original_board,
        move=move,
        attacker_squares=[move.to_square],
        target_squares=[
            chess.parse_square(target.square)
            for target in targets
            if not target.is_king
        ],
        engine=engine,
        multipv=5,
        candidate_depth=12,
        branch_depth=18,
        max_plies=32,
        resolution_grace=2,
        defense_margin_cp=50,
        min_gain_threshold=0.0,
    )

    result.outcome_status = outcome.status
    result.is_profitable = outcome.is_profitable
    result.is_acceptable = outcome.is_acceptable

    result.estimated_net_gain = outcome.net_material_gain

    result.global_material_delta = outcome.global_material_delta
    result.participant_material_delta = outcome.participant_material_delta

    result.engine_score_pawns = (
        outcome.engine_score_cp / 100.0
        if outcome.engine_score_cp is not None
        else None
    )

    result.best_defense_uci = outcome.best_defense_uci
    result.best_defense_san = outcome.best_defense_san

    result.branches_examined = outcome.branches_examined
    result.reason = outcome.reason

    return result
