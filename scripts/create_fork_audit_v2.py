import json
import random
import chess

from pathlib import Path

random.seed(20261223)

DATA = Path("data/benchmark/lichess_fork_1000.jsonl")
REPORT = Path("data/benchmark/fork_stockfish_candidates_report.json")

puzzles = {
    p["PuzzleId"]: p
    for p in map(json.loads, DATA.open(encoding="utf-8"))
}

report = json.load(REPORT.open(encoding="utf-8"))

groups = {True: {}, False: {}}

for event in report["events"]:
    if not event["official_move_is_candidate"]:
        continue

    status = event["fork"]["is_profitable"]

    if status not in groups:
        continue

    groups[status].setdefault(
        event["PuzzleId"], event
    )

selected = []

for status in [False, True]:
    entries = list(groups[status].values())
    count = min(10, len(entries))
    selected.extend(random.sample(entries, count))

print("SELECTED:", len(selected))

for number, event in enumerate(selected, 1):
    p = puzzles[event["PuzzleId"]]

    board = chess.Board(p["FEN"])
    target_ply = 2 * event["solution_move_number"] - 1

    for uci in p["MovesUCI"][:target_ply]:
        board.push_uci(uci)

    move = chess.Move.from_uci(
        p["MovesUCI"][target_ply]
    )

    san = board.san(move)

    print("\n" + "=" * 60)
    print(f"EXAMPLE {number}")
    print("PUZZLE:", p["PuzzleId"])
    print("LINK:", f"https://lichess.org/training/{p['PuzzleId']}")
    print("RATING:", p["Rating"])
    print("THEMES:", p["LichessThemes"])
    print("SOLUTION MOVE NUMBER:", event["solution_move_number"])
    print("OFFICIAL MOVE:", event["official_move"])
    print("CANDIDATE MOVE:", event["candidate_move"])
    print("RECONSTRUCTED MOVE:", san)
    print("FORK TYPE:", event["fork"]["kind"])
    print("PROFITABLE:", event["fork"]["is_profitable"])
    print("ESTIMATED GAIN:", event["fork"]["estimated_net_gain"])
    print("TARGETS:", [
        (t["piece"], t["square"])
        for t in event["fork"]["targets"]
    ])

    print("\nBOARD BEFORE MOVE:")
    print(board)

    board.push(move)

    print("\nBOARD AFTER MOVE:")
    print(board)

print("\nAUDIT COMPLETE")
