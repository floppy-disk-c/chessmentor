import json
import chess
import chess.engine

from pathlib import Path
from core.tactical_detection.fork_detector import detect_fork
from core.tactical_detection.tactical_outcome import evaluate_tactical_outcome

IDS = ["4tgyx", "8wd9O", "ehlmD", "1nQQ6", "Dn5Ca", "D0VOF"]

PATHS = [
    "data/benchmark/lichess_fork_1000.jsonl",
    "data/benchmark/one_move_tactical_puzzles.jsonl",
]

puzzles = {}

for path in PATHS:
    if Path(path).exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                p = json.loads(line)
                puzzles.setdefault(p["PuzzleId"], p)

engine = chess.engine.SimpleEngine.popen_uci("/usr/games/stockfish")

try:
    for pid in IDS:
        p = puzzles.get(pid)

        print("\n" + "=" * 55)
        print("PUZZLE:", pid)

        if p is None:
            print("NOT FOUND")
            continue

        moves = p.get("MovesUCI")

        if not moves:
            moves = [p["OpponentMoveUCI"]]
            moves += p.get("SolutionMovesUCI", [])

            if len(moves) == 1:
                moves += [p["SolutionMoveUCI"]]

        board = chess.Board(p["FEN"])

        for ply, uci in enumerate(moves):
            move = chess.Move.from_uci(uci)

            if move not in board.legal_moves:
                print("INVALID MOVE:", uci)
                break

            if ply >= 1 and ply % 2 == 1:
                san = board.san(move)

                fork = detect_fork(
                    board,
                    move,
                    allow_pawn_targets=True,
                )

                if fork.is_fork:
                    result = evaluate_tactical_outcome(
                        board,
                        move,
                        attacker_squares=[fork.attacker_square],
                        target_squares=[
                            t.square for t in fork.targets
                            if not t.is_king
                        ],
                        engine=engine,
                        multipv=5,
                        candidate_depth=16,
                        branch_depth=32,
                        max_plies=64,
                        resolution_grace=2,
                        defense_margin_cp=50,
                        min_gain_threshold=0.0,
                    )

                    print(
                        f"\nMove {(ply + 1)//2}: {san}"
                        f" | {fork.kind}"
                        f" | {result.status}"
                        f" | Gain: {result.net_material_gain}"
                        f" | Defence: {result.best_defense_san}"
                    )

            board.push(move)

finally:
    engine.quit()
