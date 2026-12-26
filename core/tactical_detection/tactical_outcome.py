"""
ChessMentor Shared Tactical Outcome Evaluator.

Designed for reuse by:
    - Fork detector
    - Pin detector
    - Skewer detector
    - Discovered attack detector
    - Other tactical recognition modules

Separates:
    1. Engine evaluation
    2. Participant tracking
    3. Material accounting
    4. Tactical outcome classification

Important:
Stockfish provides an estimate of the strongest defensive continuations.
This module does not claim to mathematically prove the best possible defence.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional

import chess
import chess.engine


# =========================================================
# CONFIGURATION
# =========================================================

PIECE_VALUE = {
    chess.PAWN: 1.0,
    chess.KNIGHT: 3.0,
    chess.BISHOP: 3.0,
    chess.ROOK: 5.0,
    chess.QUEEN: 9.0,
    chess.KING: 0.0,
}

DEFAULT_MULTIPV = 5
DEFAULT_CANDIDATE_DEPTH = 12
DEFAULT_BRANCH_DEPTH = 18

# Hard safety cap. Normal tactical lines should resolve earlier.
DEFAULT_MAX_PLIES = 32

# Give both sides an opportunity to respond after the
# original tactical pressure disappears.
DEFAULT_RESOLUTION_GRACE = 2

# Consider defensive lines within this evaluation margin
# of the engine's strongest defence.
DEFAULT_DEFENSE_MARGIN_CP = 50

DEFAULT_MIN_GAIN = 0.0


# =========================================================
# RESULT STRUCTURES
# =========================================================

@dataclass
class DefensiveBranch:
    defense_uci: str = ""
    defense_san: str = ""

    engine_score_cp: Optional[int] = None

    pv_uci: list[str] = field(default_factory=list)
    pv_san: list[str] = field(default_factory=list)

    resolved: bool = False
    resolution_reason: str = ""

    global_material_delta: Optional[float] = None
    participant_material_delta: Optional[float] = None
    conservative_net_gain: Optional[float] = None

    captured_targets: list[dict] = field(default_factory=list)
    lost_attackers: list[dict] = field(default_factory=list)

    terminal_result: Optional[str] = None

    def to_dict(self):
        return asdict(self)


@dataclass
class TacticalOutcome:
    status: str = "UNRESOLVED"

    # Zero gain is acceptable but is not strictly profitable.
    is_profitable: Optional[bool] = None
    is_acceptable: Optional[bool] = None

    net_material_gain: Optional[float] = None

    global_material_delta: Optional[float] = None
    participant_material_delta: Optional[float] = None

    engine_score_cp: Optional[int] = None

    best_defense_uci: Optional[str] = None
    best_defense_san: Optional[str] = None

    branches_examined: int = 0
    competitive_branches: int = 0

    branches: list[DefensiveBranch] = field(default_factory=list)

    reason: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class _TrackedPiece:
    participant_id: str
    role: str

    color: chess.Color
    square: Optional[chess.Square]
    piece_type: int

    captured_by: Optional[chess.Color] = None
    captured_value: Optional[float] = None
    captured_on_ply: Optional[int] = None

    @property
    def alive(self):
        return self.square is not None and self.captured_by is None


# =========================================================
# BASIC HELPERS
# =========================================================

def _piece_value(piece_type: int) -> float:
    return PIECE_VALUE[piece_type]


def _normalise_square(square) -> chess.Square:
    if isinstance(square, int):
        return square

    if isinstance(square, str):
        return chess.parse_square(square)

    raise TypeError(f"Unsupported square: {square!r}")


def _normalise_move(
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


def _material_balance(
    board: chess.Board,
    side: chess.Color,
) -> float:
    """Material balance from one player's perspective."""

    balance = 0.0

    for piece in board.piece_map().values():

        if piece.piece_type == chess.KING:
            continue

        value = _piece_value(piece.piece_type)

        if piece.color == side:
            balance += value
        else:
            balance -= value

    return balance


def _normalise_engine_infos(infos):
    if isinstance(infos, dict):
        return [infos]

    return list(infos)


def _score_cp(info, side):
    score = info.get("score")

    if score is None:
        return None

    return score.pov(side).score(mate_score=100000)


# =========================================================
# PARTICIPANT INITIALISATION
# =========================================================

def _create_participants(
    board: chess.Board,
    side: chess.Color,
    attacker_squares: Iterable,
    target_squares: Iterable,
):
    participants = []

    def add_piece(square, role, expected_color):

        square = _normalise_square(square)
        piece = board.piece_at(square)

        if piece is None:
            raise ValueError(
                f"No piece exists on {chess.square_name(square)}."
            )

        if piece.color != expected_color:
            raise ValueError(
                f"Incorrect participant colour on "
                f"{chess.square_name(square)}."
            )

        identifier = (
            f"{role}_{chess.square_name(square)}"
        )

        participants.append(
            _TrackedPiece(
                participant_id=identifier,
                role=role,
                color=piece.color,
                square=square,
                piece_type=piece.piece_type,
            )
        )

    for square in set(
        _normalise_square(s) for s in attacker_squares
    ):
        add_piece(square, "attacker", side)

    for square in set(
        _normalise_square(s) for s in target_squares
    ):
        add_piece(square, "target", not side)

    if not any(p.role == "attacker" for p in participants):
        raise ValueError("At least one attacking participant is required.")

    if not any(p.role == "target" for p in participants):
        raise ValueError("At least one target participant is required.")

    return participants


# =========================================================
# PIECE IDENTITY TRACKING
# =========================================================

def _capture_square(
    board: chess.Board,
    move: chess.Move,
) -> Optional[chess.Square]:

    if not board.is_capture(move):
        return None

    if board.is_en_passant(move):
        offset = -8 if board.turn == chess.WHITE else 8
        return move.to_square + offset

    return move.to_square


def _record_capture(
    board: chess.Board,
    move: chess.Move,
    participants: list[_TrackedPiece],
    ply: int,
):
    square = _capture_square(board, move)

    if square is None:
        return

    victim = board.piece_at(square)

    if victim is None:
        return

    capturing_side = board.turn

    for participant in participants:

        if participant.alive and participant.square == square:

            participant.captured_by = capturing_side
            participant.captured_value = _piece_value(
                participant.piece_type
            )
            participant.captured_on_ply = ply
            participant.square = None


def _move_participants(
    board: chess.Board,
    move: chess.Move,
    participants: list[_TrackedPiece],
):
    moving_square = move.from_square
    destination = move.to_square

    for participant in participants:

        if participant.alive and participant.square == moving_square:

            participant.square = destination

            if move.promotion is not None:
                participant.piece_type = move.promotion

    # Track the rook during castling as well.
    if board.is_castling(move):

        rank = chess.square_rank(moving_square)

        if chess.square_file(destination) > chess.square_file(moving_square):
            rook_from = chess.square(7, rank)
            rook_to = chess.square(5, rank)
        else:
            rook_from = chess.square(0, rank)
            rook_to = chess.square(3, rank)

        for participant in participants:

            if participant.alive and participant.square == rook_from:
                participant.square = rook_to


def _advance_position(
    board: chess.Board,
    move: chess.Move,
    participants: list[_TrackedPiece],
    ply: int,
):
    """
    Advance the board while preserving identities of all
    tracked tactical participants.
    """

    _record_capture(board, move, participants, ply)

    _move_participants(board, move, participants)

    board.push(move)

    # Update participant piece types after promotions.
    for participant in participants:

        if participant.alive:
            piece = board.piece_at(participant.square)

            if piece is None:
                raise RuntimeError(
                    "Tracked participant disappeared without "
                    "a recorded capture."
                )

            participant.piece_type = piece.piece_type


def _participant_material_delta(
    participants: list[_TrackedPiece],
    side: chess.Color,
) -> float:
    """
    Target captured by our side: positive.
    Attacker captured by opponent: negative.
    """

    gained = 0.0
    lost = 0.0

    for participant in participants:

        if participant.captured_by is None:
            continue

        value = participant.captured_value or 0.0

        if participant.role == "target":
            if participant.captured_by == side:
                gained += value

        elif participant.role == "attacker":
            if participant.captured_by != side:
                lost += value

    return round(gained - lost, 2)


def _capture_report(participants, role):
    result = []

    for participant in participants:

        if participant.role != role:
            continue

        if participant.captured_by is None:
            continue

        result.append({
            "id": participant.participant_id,
            "captured_value": participant.captured_value,
            "captured_on_ply": participant.captured_on_ply,
            "captured_by": (
                "white"
                if participant.captured_by == chess.WHITE
                else "black"
            ),
        })

    return result


# =========================================================
# TACTICAL RESOLUTION
# =========================================================

def _attacked_participants_remain(
    board: chess.Board,
    participants: list[_TrackedPiece],
    side: chess.Color,
) -> bool:
    """
    Returns True while the tactical interaction is unresolved.

    It remains active if:
      1. An attacking participant still attacks a surviving target.
      2. An opponent attacks a surviving attacking participant.

    The second condition prevents the evaluator from stopping
    immediately after a target is captured when the attacker
    is exposed to a subsequent recapture.
    """

    attackers = [
        p for p in participants
        if p.role == "attacker" and p.alive
    ]

    targets = [
        p for p in participants
        if p.role == "target" and p.alive
    ]

    if not attackers:
        return False

    # Check whether the opponent threatens an attacking piece.
    for attacker in attackers:
        piece = board.piece_at(attacker.square)

        if piece is None:
            continue

        if board.attackers(not side, attacker.square):
            return True

    # Check whether an attacking piece still threatens a target.
    for attacker in attackers:
        piece = board.piece_at(attacker.square)

        if piece is None or piece.color != side:
            continue

        attacked_squares = board.attacks(attacker.square)

        for target in targets:
            if target.square in attacked_squares:
                return True

    return False


def _attackers_lost(participants):
    return not any(
        p.role == "attacker" and p.alive
        for p in participants
    )


# =========================================================
# MATERIAL RESULT
# =========================================================

def _calculate_branch_material(
    original_board: chess.Board,
    final_board: chess.Board,
    participants: list[_TrackedPiece],
    side: chess.Color,
    initial_capture_gain: float = 0.0,
    attacker_capture_gain: float = 0.0,
):
    global_delta = (
        _material_balance(final_board, side)
        - _material_balance(original_board, side)
    )

    participant_delta = (
        _participant_material_delta(participants, side)
        + initial_capture_gain
        + attacker_capture_gain
    )

    # Conservative approach:
    # Do not claim a tactical gain larger than either
    # the total material result or participant-specific result.
    conservative_gain = min(
        global_delta,
        participant_delta,
    )

    return {
        "global": round(global_delta, 2),
        "participants": round(participant_delta, 2),
        "conservative": round(conservative_gain, 2),
    }


# =========================================================
# DEFENSIVE BRANCH ANALYSIS
# =========================================================

def _analyse_branch(
    original_board: chess.Board,
    position_after_move: chess.Board,
    initial_participants: list[_TrackedPiece],
    defense_move: chess.Move,
    engine_info: dict,
    attacking_side: chess.Color,
    *,
    max_plies: int,
    resolution_grace: int,
    initial_capture_gain: float = 0.0,
):
    branch_board = position_after_move.copy()
    participants = copy.deepcopy(initial_participants)

    score_cp = _score_cp(engine_info, attacking_side)

    pv = list(engine_info.get("pv", []))

    if not pv:
        return DefensiveBranch(
            defense_uci=defense_move.uci(),
            defense_san=position_after_move.san(defense_move),
            engine_score_cp=score_cp,
            resolved=False,
            resolution_reason="Engine returned no principal variation.",
        )

    # Ensure the recorded PV starts with the forced defence.
    if pv[0] != defense_move:
        pv = [defense_move] + [
            m for m in pv if m != defense_move
        ]

    pv = pv[:max_plies]

    san_moves = []
    uci_moves = []

    resolved = False
    resolution_reason = ""
    terminal_result = None
    material_state_at_resolution = None

    quiet_remaining = None
    attacker_capture_gain = 0.0

    for index, move in enumerate(pv):

        if move not in branch_board.legal_moves:
            resolution_reason = "Engine variation contained an illegal move."
            break

        san = branch_board.san(move)

        uci_moves.append(move.uci())
        san_moves.append(san)

        # Count captures made by tracked attacking pieces.
        # Tracked targets are already credited by the participant ledger,
        # so they must not be counted a second time.
        capture_square = _capture_square(branch_board, move)

        if capture_square is not None:
            victim = branch_board.piece_at(capture_square)

            mover_is_attacker = any(
                participant.role == "attacker"
                and participant.alive
                and participant.square == move.from_square
                for participant in participants
            )

            victim_is_tracked_target = any(
                participant.role == "target"
                and participant.alive
                and participant.square == capture_square
                for participant in participants
            )

            if (
                mover_is_attacker
                and victim is not None
                and victim.color != attacking_side
                and not victim_is_tracked_target
            ):
                attacker_capture_gain += _piece_value(
                    victim.piece_type
                )

        _advance_position(
            branch_board,
            move,
            participants,
            index + 1,
        )

        # Check terminal positions first.
        if branch_board.is_checkmate():

            winner = not branch_board.turn

            if winner == attacking_side:
                terminal_result = "CHECKMATE_WIN"
            else:
                terminal_result = "CHECKMATE_LOSS"

            resolved = True
            resolution_reason = "Continuation ended in checkmate."
            break

        if branch_board.is_game_over(claim_draw=False):
            outcome = branch_board.outcome(claim_draw=False)
            terminal_result = "DRAW"
            resolved = True
            termination = outcome.termination.name.lower().replace("_", " ")
            resolution_reason = (
                f"Continuation ended in {termination}."
            )
            break

        if resolved:
            continue

        # If all attacking participants have been captured,
        # the tactical interaction is resolved.
        if _attackers_lost(participants):
            resolved = True
            resolution_reason = "All tracked attacking pieces were captured."
            material_state_at_resolution = (
                branch_board.copy(),
                copy.deepcopy(participants),
                attacker_capture_gain,
            )
            continue

        pressure_active = _attacked_participants_remain(
            branch_board,
            participants,
            attacking_side,
        )

        if pressure_active:
            quiet_remaining = None

        else:
            if quiet_remaining is None:
                quiet_remaining = resolution_grace

            else:
                quiet_remaining -= 1

                if quiet_remaining <= 0:
                    resolved = True
                    resolution_reason = (
                        "Tactical pressure disappeared and both sides "
                        "had an opportunity to respond."
                    )
                    material_state_at_resolution = (
                        branch_board.copy(),
                        copy.deepcopy(participants),
                        attacker_capture_gain,
                    )

    if not resolved and not resolution_reason:
        resolution_reason = (
            "The principal variation ended before the tactical "
            "interaction was resolved."
        )

    material_board = branch_board
    material_participants = participants
    material_attacker_capture_gain = attacker_capture_gain
    if terminal_result is None and material_state_at_resolution is not None:
        (
            material_board,
            material_participants,
            material_attacker_capture_gain,
        ) = material_state_at_resolution

    material = _calculate_branch_material(
        original_board,
        material_board,
        material_participants,
        attacking_side,
        initial_capture_gain=initial_capture_gain,
        attacker_capture_gain=material_attacker_capture_gain,
    )

    return DefensiveBranch(
        defense_uci=defense_move.uci(),
        defense_san=position_after_move.san(defense_move),
        engine_score_cp=score_cp,
        pv_uci=uci_moves,
        pv_san=san_moves,
        resolved=resolved,
        resolution_reason=resolution_reason,
        global_material_delta=material["global"],
        participant_material_delta=material["participants"],
        conservative_net_gain=material["conservative"],
        captured_targets=_capture_report(material_participants, "target"),
        lost_attackers=_capture_report(material_participants, "attacker"),
        terminal_result=terminal_result,
    )


# =========================================================
# MAIN SHARED EVALUATOR
# =========================================================

def evaluate_tactical_outcome(
    board: chess.Board,
    move: chess.Move | str,
    *,
    attacker_squares: Iterable,
    target_squares: Iterable,
    engine: chess.engine.SimpleEngine,
    multipv: int = DEFAULT_MULTIPV,
    candidate_depth: int = DEFAULT_CANDIDATE_DEPTH,
    branch_depth: int = DEFAULT_BRANCH_DEPTH,
    max_plies: int = DEFAULT_MAX_PLIES,
    resolution_grace: int = DEFAULT_RESOLUTION_GRACE,
    defense_margin_cp: int = DEFAULT_DEFENSE_MARGIN_CP,
    min_gain_threshold: float = DEFAULT_MIN_GAIN,
) -> TacticalOutcome:
    """
    Evaluate the material outcome of a tactical move.

    Parameters
    ----------
    board:
        Position BEFORE the candidate move.

    move:
        Candidate move in SAN, UCI, or chess.Move format.

    attacker_squares:
        Squares occupied by attacking participants AFTER
        the candidate move.

    target_squares:
        Squares occupied by enemy tactical targets AFTER
        the candidate move.

    engine:
        Already-running python-chess Stockfish engine.

    multipv:
        Number of defensive candidates to investigate.

    candidate_depth:
        Initial depth for finding defensive candidates.

    branch_depth:
        Depth used to analyse each forced defensive move.

    max_plies:
        Hard safety limit for replaying each continuation.

    resolution_grace:
        Number of additional plies after the tactical
        pressure disappears.

    defense_margin_cp:
        Include competitive defensive lines within this
        centipawn margin of the strongest defence.

    min_gain_threshold:
        Zero means equal material is acceptable.
    """

    if not isinstance(board, chess.Board):
        raise TypeError("board must be a chess.Board.")

    if engine is None:
        raise ValueError("A running Stockfish engine is required.")

    if multipv < 1:
        raise ValueError("multipv must be at least 1.")

    if max_plies < 1 or resolution_grace < 0:
        raise ValueError("Invalid continuation limits.")

    side = board.turn

    move = _normalise_move(board, move)

    if move not in board.legal_moves:
        raise ValueError(f"Illegal candidate move: {move.uci()}")

    original_board = board.copy()

    initial_capture_gain = 0.0
    initial_capture_square = _capture_square(board, move)

    if initial_capture_square is not None:
        initial_victim = board.piece_at(initial_capture_square)

        if initial_victim is not None and initial_victim.color != side:
            initial_capture_gain = _piece_value(
                initial_victim.piece_type
            )

    position_after_move = board.copy()
    position_after_move.push(move)

    # Immediate checkmate requires no material calculation.
    if position_after_move.is_checkmate():
        return TacticalOutcome(
            status="PROFITABLE",
            is_profitable=True,
            is_acceptable=True,
            reason="The tactical move delivers immediate checkmate.",
        )

    if position_after_move.is_stalemate():
        return TacticalOutcome(
            status="DRAW",
            is_profitable=False,
            is_acceptable=True,
            net_material_gain=0.0,
            reason="The tactical move produces immediate stalemate.",
        )

    participants = _create_participants(
        position_after_move,
        side,
        attacker_squares,
        target_squares,
    )

    if not _attacked_participants_remain(
        position_after_move,
        participants,
        side,
    ):
        raise ValueError(
            "The supplied participants do not form an active "
            "attacking relationship after the candidate move."
        )

    # -----------------------------------------------------
    # 1. Find the opponent's strongest defensive candidates.
    # -----------------------------------------------------

    infos = engine.analyse(
        position_after_move,
        chess.engine.Limit(depth=candidate_depth),
        multipv=multipv,
    )

    infos = _normalise_engine_infos(infos)

    defense_moves = []

    for info in infos:

        pv = info.get("pv", [])

        if not pv:
            continue

        defense = pv[0]

        if defense not in position_after_move.legal_moves:
            continue

        if defense not in defense_moves:
            defense_moves.append(defense)

    if not defense_moves:
        return TacticalOutcome(
            status="UNRESOLVED",
            is_acceptable=None,
            reason="Stockfish returned no defensive candidates.",
        )

    # -----------------------------------------------------
    # 2. Analyse each defensive move independently.
    # -----------------------------------------------------

    branches = []

    for defense in defense_moves:

        forced_info = engine.analyse(
            position_after_move,
            chess.engine.Limit(depth=branch_depth),
            root_moves=[defense],
        )

        branch = _analyse_branch(
            original_board,
            position_after_move,
            participants,
            defense,
            forced_info,
            side,
            max_plies=max_plies,
            resolution_grace=resolution_grace,
            initial_capture_gain=initial_capture_gain,
        )

        branches.append(branch)

    # -----------------------------------------------------
    # 3. Identify the strongest defensive responses.
    # -----------------------------------------------------

    scored_branches = [
        branch for branch in branches
        if branch.engine_score_cp is not None
    ]

    if not scored_branches:
        return TacticalOutcome(
            status="UNRESOLVED",
            branches_examined=len(branches),
            branches=branches,
            reason="No defensive branch received a usable engine score.",
        )

    # Lower score from the attacking side's perspective
    # represents a stronger defence for the opponent.
    strongest_defense_score = min(
        branch.engine_score_cp
        for branch in scored_branches
    )

    competitive = [
        branch for branch in branches
        if (
            branch.engine_score_cp is not None
            and branch.engine_score_cp
            <= strongest_defense_score + defense_margin_cp
        )
    ]

    best_defense = min(
        scored_branches,
        key=lambda branch: branch.engine_score_cp,
    )

    # -----------------------------------------------------
    # 4. Do not guess unresolved defensive lines.
    # -----------------------------------------------------

    unresolved = [
        branch for branch in competitive
        if not branch.resolved
    ]

    if unresolved:
        return TacticalOutcome(
            status="UNRESOLVED",
            is_acceptable=None,
            engine_score_cp=best_defense.engine_score_cp,
            best_defense_uci=best_defense.defense_uci,
            best_defense_san=best_defense.defense_san,
            branches_examined=len(branches),
            competitive_branches=len(competitive),
            branches=branches,
            reason=(
                f"{len(unresolved)} competitive defensive line(s) "
                "did not resolve within the continuation limit."
            ),
        )

    # -----------------------------------------------------
    # 5. Handle forced mate against the attacking side.
    # -----------------------------------------------------

    if any(
        branch.terminal_result == "CHECKMATE_LOSS"
        for branch in competitive
    ):
        return TacticalOutcome(
            status="UNPROFITABLE",
            is_profitable=False,
            is_acceptable=False,
            engine_score_cp=best_defense.engine_score_cp,
            best_defense_uci=best_defense.defense_uci,
            best_defense_san=best_defense.defense_san,
            branches_examined=len(branches),
            competitive_branches=len(competitive),
            branches=branches,
            reason="A competitive defensive line delivers checkmate against the attacking side.",
        )

    if all(
        branch.terminal_result == "CHECKMATE_WIN"
        for branch in competitive
    ):
        return TacticalOutcome(
            status="PROFITABLE",
            is_profitable=True,
            is_acceptable=True,
            engine_score_cp=best_defense.engine_score_cp,
            best_defense_uci=best_defense.defense_uci,
            best_defense_san=best_defense.defense_san,
            branches_examined=len(branches),
            competitive_branches=len(competitive),
            branches=branches,
            reason="Every competitive defensive line ends in checkmate for the attacking side.",
        )

    # -----------------------------------------------------
    # 6. Calculate conservative worst-case material gain.
    # -----------------------------------------------------

    def outcome_gain(branch):
        if branch.terminal_result == "CHECKMATE_WIN":
            return float("inf")
        if branch.terminal_result == "DRAW":
            return 0.0
        return branch.conservative_net_gain

    gains = [
        gain
        for branch in competitive
        if (gain := outcome_gain(branch)) is not None
    ]

    if not gains:
        return TacticalOutcome(
            status="UNRESOLVED",
            best_defense_uci=best_defense.defense_uci,
            best_defense_san=best_defense.defense_san,
            branches_examined=len(branches),
            competitive_branches=len(competitive),
            branches=branches,
            reason="No resolved material outcome was available.",
        )

    net_gain = min(gains)

    # Use the branch producing the most conservative result.
    worst_branch = min(
        competitive,
        key=lambda branch: (
            outcome_gain(branch)
            if outcome_gain(branch) is not None
            else float("-inf")
        ),
    )

    if net_gain == 0 and any(
        branch.terminal_result == "DRAW"
        for branch in competitive
    ):
        status = "DRAW"
        acceptable = True
        profitable = False

    elif net_gain < min_gain_threshold:
        status = "UNPROFITABLE"
        acceptable = False
        profitable = False

    elif net_gain > 0:
        status = "PROFITABLE"
        acceptable = True
        profitable = True

    else:
        status = "EQUAL"
        acceptable = True
        profitable = False

    return TacticalOutcome(
        status=status,
        is_profitable=profitable,
        is_acceptable=acceptable,
        net_material_gain=round(net_gain, 2),
        global_material_delta=worst_branch.global_material_delta,
        participant_material_delta=worst_branch.participant_material_delta,
        engine_score_cp=best_defense.engine_score_cp,
        best_defense_uci=best_defense.defense_uci,
        best_defense_san=best_defense.defense_san,
        branches_examined=len(branches),
        competitive_branches=len(competitive),
        branches=branches,
        reason=(
            f"Conservative material outcome: {net_gain:+.2f} pawns. "
            f"Evaluated {len(competitive)} competitive defensive line(s)."
        ),
    )
