import json
import random
import chess
from pathlib import Path

random.seed(20261223)

DATA = Path("data/benchmark/lichess_fork_1000.jsonl")
REPORT = Path("data/benchmark/fork_1000_detection_report.json")
OUTPUT = Path("data/benchmark/fork_manual_audit_sample.json")

puzzles = {
    p["PuzzleId"]: p
    for p in map(json.loads, DATA.open(encoding="utf-8"))
}

report = json.load(REPORT.open(encoding="utf-8"))

groups = {
    True: [],
    False: [],
    None: [],
}

for result in report["puzzle_results"]:
    if not result["fork_events"]:
        continue

    event = result["fork_events"][0]
    groups[event["is_profitable"]].append(
        (result, event)
    )

selected = []

for status, count in [(True, 10), (False, 10)]:
    selected.extend(
        random.sample(groups[status], min(count, len(groups[status])))
    )

if len(selected) < 20:
    remaining = [
        item for status in groups
        for item in groups[status]
        if item not in selected
    ]
    selected.extend(
        random.sample(remaining, min(20 - len(selected), len(remaining)))
    )

sample = []

for result, event in selected:
    puzzle = puzzles[result["PuzzleId"]]
    board = chess.Board(puzzle["FEN"])

    before_fen = None
    after_fen = None

    for index, uci in enumerate(puzzle["MovesUCI"]):
        move = chess.Move.from_uci(uci)

        if index == event["ply_index"]:
            before_fen = board.fen()
            san = board.san(move)
            board.push(move)
            after_fen = board.fen()
            break

        board.push(move)

    item = {
        "PuzzleId": puzzle["PuzzleId"],
        "Rating": puzzle["Rating"],
        "LichessURL": f"https://lichess.org/training/{puzzle['PuzzleId']}",
        "SolutionMoveNumber": event["solution_move_number"],
        "MoveSAN": event["move_san"],
        "ForkType": event["kind"],
        "Targets": event["targets"],
        "EstimatedProfitable": event["is_profitable"],
        "EstimatedGain": event["estimated_net_gain"],
        "BestDefence": event["best_defense_san"],
        "BeforeMoveFEN": before_fen,
        "AfterMoveFEN": after_fen,
        "Reason": event["reason"],
    }

    sample.append(item)

OUTPUT.write_text(
    json.dumps(sample, indent=2),
    encoding="utf-8",
)

print("MANUAL AUDIT SAMPLE:", len(sample))
print("SAVED:", OUTPUT)

for i, item in enumerate(sample, 1):
    print(
        f"\n{i}. {item['PuzzleId']} | "
        f"{item['ForkType']} | "
        f"{item['MoveSAN']} | "
        f"Profitable: {item['EstimatedProfitable']}"
    )
    print(item["LichessURL"])
    print("Targets:", [
        f"{t['piece']} on {t['square']}"
        for t in item["Targets"]
    ])
