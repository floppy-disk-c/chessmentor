import json
import math

import chess

from pathlib import Path
from core.tactical_detection.pin_detector import detect_pins

INPUT = Path("data/benchmark/lichess_pin_1000.jsonl")
OUTPUT = Path("data/benchmark/pin_1000_detection_report.json")

with INPUT.open(encoding="utf-8") as f:
    puzzles = [json.loads(line) for line in f]

print("PUZZLES LOADED:", len(puzzles))

puzzle_results = []
all_events = []

valid_puzzles = 0
invalid_puzzles = 0
total_solver_moves = 0


def serialise_pin(pin):
    data = pin.to_dict()

    if isinstance(data["expected_gain"], float):
        if math.isinf(data["expected_gain"]):
            data["expected_gain"] = "INF"

    return data


def record_pins(
    puzzle,
    board,
    pins,
    move_number,
    phase,
    san,
):
    events = []

    for pin in pins:
        event = {
            "PuzzleId": puzzle["PuzzleId"],
            "Rating": puzzle["Rating"],
            "Themes": puzzle["LichessThemes"],
            "SolutionMoveNumber": move_number,
            "SolutionMoveSAN": san,
            "Phase": phase,
            "FEN": board.fen(),
            **serialise_pin(pin),
        }

        events.append(event)
        all_events.append(event)

    return events


for number, puzzle in enumerate(puzzles, 1):

    board = chess.Board(puzzle["FEN"])
    detected_events = []
    error = None
    solver_moves = 0

    try:
        for ply, uci in enumerate(puzzle["MovesUCI"]):

            move = chess.Move.from_uci(uci)

            if move not in board.legal_moves:
                raise ValueError(
                    f"Illegal move at ply {ply}: {uci}"
                )

            is_solver_move = (
                ply >= 1 and ply % 2 == 1
            )

            if is_solver_move:

                solver_moves += 1
                total_solver_moves += 1

                solver_side = board.turn
                san = board.san(move)

                # -----------------------------------------
                # Position BEFORE solver move
                # -----------------------------------------

                before_board = board.copy(stack=False)

                before_pins = detect_pins(
                    before_board,
                    side=solver_side,
                )

                detected_events.extend(
                    record_pins(
                        puzzle,
                        before_board,
                        before_pins,
                        (ply + 1) // 2,
                        "BEFORE_MOVE",
                        san,
                    )
                )

                # -----------------------------------------
                # Position AFTER solver move
                # -----------------------------------------

                board.push(move)

                after_board = board.copy(stack=False)

                after_pins = detect_pins(
                    after_board,
                    side=solver_side,
                )

                detected_events.extend(
                    record_pins(
                        puzzle,
                        after_board,
                        after_pins,
                        (ply + 1) // 2,
                        "AFTER_MOVE",
                        san,
                    )
                )

            else:
                board.push(move)

        valid_puzzles += 1

    except Exception as exc:
        invalid_puzzles += 1
        error = str(exc)

    puzzle_results.append({
        "PuzzleId": puzzle["PuzzleId"],
        "Rating": puzzle["Rating"],
        "SolverMovesChecked": solver_moves,
        "PinsDetected": len(detected_events),
        "PinEvents": detected_events,
        "Error": error,
    })

    if number % 25 == 0:
        print(
            f"Processed {number}/{len(puzzles)} | "
            f"Valid: {valid_puzzles} | "
            f"Pin events: {len(all_events)}"
        )


# =====================================================
# SUMMARY
# =====================================================

absolute = [
    event for event in all_events
    if event["kind"] == "ABSOLUTE"
]

relative = [
    event for event in all_events
    if event["kind"] == "RELATIVE"
]

before_events = [
    event for event in all_events
    if event["Phase"] == "BEFORE_MOVE"
]

after_events = [
    event for event in all_events
    if event["Phase"] == "AFTER_MOVE"
]

puzzles_with_pins = {
    event["PuzzleId"] for event in all_events
}

puzzles_without_pins = [
    result["PuzzleId"]
    for result in puzzle_results
    if result["PinsDetected"] == 0
    and result["Error"] is None
]

report = {
    "total_puzzles": len(puzzles),
    "valid_puzzles": valid_puzzles,
    "invalid_puzzles": invalid_puzzles,
    "solver_moves_checked": total_solver_moves,

    "puzzles_with_detected_pins": len(puzzles_with_pins),
    "puzzles_without_detected_pins": len(puzzles_without_pins),

    "total_pin_events": len(all_events),
    "absolute_pin_events": len(absolute),
    "relative_pin_events": len(relative),

    "pins_before_solver_move": len(before_events),
    "pins_after_solver_move": len(after_events),

    "missed_puzzle_ids": puzzles_without_pins,

    "pin_events": all_events,
    "puzzle_results": puzzle_results,
}

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

temp = OUTPUT.with_suffix(".tmp")

temp.write_text(
    json.dumps(report, indent=2, allow_nan=False),
    encoding="utf-8",
)

temp.replace(OUTPUT)

print("\n" + "=" * 55)
print("PIN DETECTOR — 1000 PUZZLE EVALUATION")
print("=" * 55)

print("Total puzzles:", len(puzzles))
print("Valid puzzles:", valid_puzzles)
print("Invalid puzzles:", invalid_puzzles)
print("Solver moves examined:", total_solver_moves)

print("\nGEOMETRIC DETECTION")
print("Puzzles with pins:", len(puzzles_with_pins))
print("Puzzles without detected pins:", len(puzzles_without_pins))
print("Total pin events:", len(all_events))

print("\nPIN CLASSIFICATION")
print("Absolute:", len(absolute))
print("Relative:", len(relative))

print("\nPOSITION")
print("Before solver move:", len(before_events))
print("After solver move:", len(after_events))

print("\nREPORT:", OUTPUT)
