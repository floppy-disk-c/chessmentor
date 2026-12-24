import json
import chess
import chess.engine

from pathlib import Path
from core.tactical_detection.fork_detector import detect_fork

INPUT = Path("data/benchmark/lichess_fork_1000.jsonl")
OUTPUT = Path("data/benchmark/fork_1000_detection_report.json")

ENGINE_PATH = "/usr/games/stockfish"
ENGINE_DEPTH = 14

with INPUT.open(encoding="utf-8") as f:
    puzzles = [json.loads(line) for line in f]

print("PUZZLES LOADED:", len(puzzles))
print("Starting Stockfish...")

engine = chess.engine.SimpleEngine.popen_uci(ENGINE_PATH)

puzzle_results = []
all_forks = []

valid_puzzles = 0
invalid_puzzles = 0
total_solver_moves = 0

try:
    for puzzle_number, puzzle in enumerate(puzzles, 1):

        puzzle_id = puzzle["PuzzleId"]
        board = chess.Board(puzzle["FEN"])

        moves = puzzle.get("MovesUCI")

        if not moves:
            moves = (
                [puzzle["OpponentMoveUCI"]]
                + puzzle["SolutionMovesUCI"]
            )

        detected_forks = []
        solver_moves = 0
        error = None

        try:
            for ply_index, uci in enumerate(moves):

                move = chess.Move.from_uci(uci)

                if move not in board.legal_moves:
                    raise ValueError(
                        f"Illegal move at ply {ply_index}: {uci}"
                    )

                san = board.san(move)

                # Ply 0 is the opponent's initial move.
                # Plies 1, 3, 5... belong to the puzzle solver.
                is_solver_move = (
                    ply_index >= 1 and ply_index % 2 == 1
                )

                if is_solver_move:
                    solver_moves += 1
                    total_solver_moves += 1

                    result = detect_fork(
                        board,
                        move,
                        engine=engine,
                        depth=ENGINE_DEPTH,
                        allow_pawn_targets=True,
                    )

                    if result.is_fork:

                        event = {
                            "PuzzleId": puzzle_id,
                            "Rating": puzzle["Rating"],
                            "solution_move_number": (ply_index + 1) // 2,
                            "ply_index": ply_index,
                            "move_uci": uci,
                            "move_san": san,
                            **result.to_dict(),
                        }

                        detected_forks.append(event)
                        all_forks.append(event)

                board.push(move)

            valid_puzzles += 1

        except Exception as exc:
            invalid_puzzles += 1
            error = str(exc)

        puzzle_results.append({
            "PuzzleId": puzzle_id,
            "Rating": puzzle["Rating"],
            "solution_moves_checked": solver_moves,
            "forks_detected": len(detected_forks),
            "fork_events": detected_forks,
            "error": error,
        })

        if puzzle_number % 25 == 0:
            print(
                f"Processed {puzzle_number}/{len(puzzles)} | "
                f"Valid: {valid_puzzles} | "
                f"Fork events: {len(all_forks)} | "
                f"Solver moves: {total_solver_moves}"
            )

finally:
    engine.quit()


# -------------------------------------------------
# SUMMARY
# -------------------------------------------------

absolute = [
    x for x in all_forks if x["kind"] == "ABSOLUTE"
]

relative = [
    x for x in all_forks if x["kind"] == "RELATIVE"
]

profitable = [
    x for x in all_forks if x["is_profitable"] is True
]

unprofitable = [
    x for x in all_forks if x["is_profitable"] is False
]

not_evaluated = [
    x for x in all_forks if x["is_profitable"] is None
]

puzzles_with_forks = [
    p for p in puzzle_results
    if p["forks_detected"] > 0
]

puzzles_without_forks = [
    p["PuzzleId"] for p in puzzle_results
    if p["forks_detected"] == 0 and p["error"] is None
]

report = {
    "dataset": str(INPUT),
    "total_puzzles": len(puzzles),
    "valid_puzzles": valid_puzzles,
    "invalid_puzzles": invalid_puzzles,
    "total_solver_moves_checked": total_solver_moves,

    "puzzles_with_detected_forks": len(puzzles_with_forks),
    "puzzles_without_detected_forks": len(puzzles_without_forks),

    "total_fork_events": len(all_forks),

    "absolute_fork_events": len(absolute),
    "relative_fork_events": len(relative),

    "profitable_events": len(profitable),
    "unprofitable_events": len(unprofitable),
    "not_evaluated_events": len(not_evaluated),

    "missed_puzzle_ids": puzzles_without_forks,

    "fork_events": all_forks,
    "puzzle_results": puzzle_results,
}

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

temp = OUTPUT.with_suffix(".tmp")
temp.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)
temp.replace(OUTPUT)

print("\n" + "=" * 55)
print("FORK DETECTOR — 1000 PUZZLE EVALUATION")
print("=" * 55)

print("Total puzzles:", len(puzzles))
print("Valid puzzles:", valid_puzzles)
print("Invalid puzzles:", invalid_puzzles)
print("Solver moves examined:", total_solver_moves)

print("\nGEOMETRIC DETECTION")
print("Puzzles with forks:", len(puzzles_with_forks))
print("Puzzles without detected forks:", len(puzzles_without_forks))
print("Total fork events:", len(all_forks))

print("\nFORK CLASSIFICATION")
print("Absolute:", len(absolute))
print("Relative:", len(relative))

print("\nPROFITABILITY")
print("Profitable:", len(profitable))
print("Unprofitable:", len(unprofitable))
print("Not evaluated:", len(not_evaluated))

print("\nREPORT SAVED:", OUTPUT)
