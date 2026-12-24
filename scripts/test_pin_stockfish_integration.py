import json
import random
import chess
import chess.engine

from pathlib import Path

from core.tactical_detection.pin_detector import detect_pins
from core.tactical_detection.pin_evaluator import evaluate_pin_after_move


DATA = Path("data/benchmark/lichess_pin_1000.jsonl")
REPORT = Path("data/benchmark/pin_1000_detection_report.json")

rng = random.Random(20261223)

with DATA.open(encoding="utf-8") as f:
    puzzles = {
        p["PuzzleId"]: p
        for p in map(json.loads, f)
    }

with REPORT.open(encoding="utf-8") as f:
    report = json.load(f)

events = [
    e for e in report["pin_events"]
    if e["Phase"] == "AFTER_MOVE"
]

selected = []

for kind in ("ABSOLUTE", "RELATIVE"):
    candidates = [
        e for e in events
        if e["kind"] == kind
    ]

    rng.shuffle(candidates)

    selected.extend(candidates[:3])

engine = chess.engine.SimpleEngine.popen_uci(
    "/usr/games/stockfish"
)

try:
    for event in selected:

        puzzle = puzzles[event["PuzzleId"]]

        board = chess.Board(puzzle["FEN"])

        target_ply = (
            2 * event["SolutionMoveNumber"] - 1
        )

        for uci in puzzle["MovesUCI"][:target_ply]:
            board.push_uci(uci)

        move = chess.Move.from_uci(
            puzzle["MovesUCI"][target_ply]
        )

        san = board.san(move)

        after = board.copy()
        after.push(move)

        # Re-detect the pin in the reconstructed position.
        pins = detect_pins(after, side=board.turn)

        pin = next(
            (
                p for p in pins
                if p.attacker_sq == event["attacker_sq"]
                and p.pinned_sq == event["pinned_sq"]
                and p.rear_sq == event["rear_sq"]
                and p.kind == event["kind"]
            ),
            None,
        )

        print("\n" + "=" * 60)
        print("PUZZLE:", puzzle["PuzzleId"])
        print("RATING:", puzzle["Rating"])
        print("MOVE:", san)

        if pin is None:
            print("Pin could not be reproduced. Skipping.")
            continue

        print("PIN TYPE:", pin.kind)
        print("A:", pin.attacker_sq)
        print("B:", pin.pinned_sq)
        print("C:", pin.rear_sq)

        outcome = evaluate_pin_after_move(
            board,
            move,
            pin,
            engine,
        )

        print("\nSTOCKFISH OUTCOME")
        print("STATUS:", outcome.status)
        print("ACCEPTABLE:", outcome.is_acceptable)
        print("MATERIAL GAIN:", outcome.net_material_gain)
        print("GLOBAL CHANGE:", outcome.global_material_delta)
        print("PARTICIPANT CHANGE:", outcome.participant_material_delta)
        print("BEST DEFENCE:", outcome.best_defense_san)
        print("BRANCHES:", outcome.branches_examined)
        print("REASON:", outcome.reason)

        for branch in outcome.branches:
            print(
                "\nDEFENCE:", branch.defense_san,
                "| Gain:", branch.conservative_net_gain,
                "| Resolved:", branch.resolved,
                "| Line:", " ".join(branch.pv_san),
            )

finally:
    engine.quit()
