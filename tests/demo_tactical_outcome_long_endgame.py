import json
import chess
import chess.engine

from core.tactical_detection.fork_detector import detect_fork
from core.tactical_detection.tactical_outcome import evaluate_tactical_outcome

def main():
    with open("data/benchmark/lichess_fork_1000.jsonl") as f:
        puzzles = [json.loads(line) for line in f]

    puzzle = next(x for x in puzzles if x["PuzzleId"] == "8wd9O")

    board = chess.Board(puzzle["FEN"])
    board.push_uci(puzzle["MovesUCI"][0])

    move = chess.Move.from_uci(puzzle["MovesUCI"][1])

    engine = chess.engine.SimpleEngine.popen_uci("/usr/games/stockfish")

    try:
        fork = detect_fork(
            board,
            move,
            allow_pawn_targets=True,
        )

        assert fork.is_fork
        assert fork.kind == "ABSOLUTE"

        result = evaluate_tactical_outcome(
            board,
            move,
            attacker_squares=[fork.attacker_square],
            target_squares=[
                target.square for target in fork.targets if not target.is_king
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

        assert result.status == "EQUAL"
        assert result.net_material_gain == 0.0
        assert result.is_acceptable is True

        print("PASS: Long endgame fork.")
        print("Status:", result.status)
        print("Net gain:", result.net_material_gain)
        print("Branches:", result.branches_examined)
        print("Best defence:", result.best_defense_san)

    finally:
        engine.quit()


if __name__ == "__main__":
    main()
