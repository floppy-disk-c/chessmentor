import json
import chess
import chess.engine

from core.tactical_detection.fork_detector import detect_fork

with open("data/benchmark/one_move_tactical_puzzles.jsonl") as f:
    puzzles = [json.loads(line) for line in f]

p = next(x for x in puzzles if x["PuzzleId"] == "D0VOF")

board = chess.Board(p["FEN"])
board.push_uci(p["OpponentMoveUCI"])

engine = chess.engine.SimpleEngine.popen_uci("/usr/games/stockfish")

try:
    result = detect_fork(
        board,
        p["SolutionMoveUCI"],
        engine=engine,
        depth=14,
    )

    assert result.is_fork
    assert result.kind == "RELATIVE"
    assert result.is_profitable is True

    print("PASS: Profitable relative fork detected.")
    print("Estimated gain:", result.estimated_net_gain)
    print("Best defence:", result.best_defense_san)

finally:
    engine.quit()
