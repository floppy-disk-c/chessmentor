import json
import chess
import chess.engine

from core.tactical_detection.fork_detector import detect_fork
from core.tactical_detection.tactical_outcome import evaluate_tactical_outcome


def test_position(name, board, move, engine):
    print("\n" + "=" * 60)
    print(name)
    print("=" * 60)

    fork = detect_fork(
        board,
        move,
        allow_pawn_targets=True,
    )

    print("Geometric fork:", fork.is_fork)
    print("Fork type:", fork.kind)

    if not fork.is_fork:
        print("No fork detected. Skipping.")
        return

    outcome = evaluate_tactical_outcome(
        board,
        move,
        attacker_squares=[fork.attacker_square],
        target_squares=[t.square for t in fork.targets],
        engine=engine,
        multipv=5,
        candidate_depth=12,
        branch_depth=18,
        max_plies=32,
        resolution_grace=2,
        defense_margin_cp=50,
        min_gain_threshold=0.0,
    )

    print("\nNEW EVALUATOR RESULT")
    print("Status:", outcome.status)
    print("Acceptable:", outcome.is_acceptable)
    print("Strictly profitable:", outcome.is_profitable)
    print("Net material gain:", outcome.net_material_gain)
    print("Global material change:", outcome.global_material_delta)
    print("Participant material change:", outcome.participant_material_delta)
    print("Engine evaluation:", outcome.engine_score_cp)
    print("Best defence:", outcome.best_defense_san)
    print("Branches examined:", outcome.branches_examined)
    print("Competitive branches:", outcome.competitive_branches)
    print("Reason:", outcome.reason)

    print("\nDEFENSIVE BRANCHES")

    for branch in outcome.branches:
        print(
            branch.defense_san,
            "| Score:", branch.engine_score_cp,
            "| Resolved:", branch.resolved,
            "| Global:", branch.global_material_delta,
            "| Participants:", branch.participant_material_delta,
            "| Conservative:", branch.conservative_net_gain,
            "| Reason:", branch.resolution_reason,
        )


engine = chess.engine.SimpleEngine.popen_uci(
    "/usr/games/stockfish"
)

try:
    # Test 1: Equal material outcome.
    board = chess.Board(
        "r3b1k1/8/8/1N6/8/8/8/4K3 w - - 0 1"
    )

    test_position(
        "TEST 1 — Ra5 equal-material refutation",
        board,
        "b5c7",
        engine,
    )

    # Test 2: Intermediate check and negative material.
    board = chess.Board(
        "r5k1/8/1P2b3/1N6/8/4P3/4K3/8 w - - 0 1"
    )

    test_position(
        "TEST 2 — Bc4+ tactical refutation",
        board,
        "b5c7",
        engine,
    )

    # Test 3: Real Lichess relative fork.
    with open(
        "data/benchmark/one_move_tactical_puzzles.jsonl",
        encoding="utf-8",
    ) as f:
        puzzles = [json.loads(line) for line in f]

    puzzle = next(
        p for p in puzzles
        if p["PuzzleId"] == "D0VOF"
    )

    board = chess.Board(puzzle["FEN"])
    board.push_uci(puzzle["OpponentMoveUCI"])

    test_position(
        "TEST 3 — Lichess puzzle D0VOF",
        board,
        puzzle["SolutionMoveUCI"],
        engine,
    )

finally:
    engine.quit()
