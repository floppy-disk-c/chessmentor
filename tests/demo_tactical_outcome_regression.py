import json
import chess
import chess.engine

from core.tactical_detection.tactical_outcome import (
    evaluate_tactical_outcome
)


def evaluate(board, move, attackers, targets, engine):
    return evaluate_tactical_outcome(
        board,
        move,
        attacker_squares=attackers,
        target_squares=targets,
        engine=engine,
        multipv=5,
        candidate_depth=12,
        branch_depth=18,
        max_plies=32,
        resolution_grace=2,
        defense_margin_cp=50,
        min_gain_threshold=0.0,
    )


def main():
    engine = chess.engine.SimpleEngine.popen_uci(
        "/usr/games/stockfish"
    )

    try:
        # Test 1: Equal exchange after Ra5.
        board = chess.Board(
            "r3b1k1/8/8/1N6/8/8/8/4K3 w - - 0 1"
        )

        result = evaluate(
            board, "b5c7", ["c7"], ["a8", "e8"], engine
        )

        assert result.status == "EQUAL"
        assert result.is_acceptable is True
        assert result.net_material_gain == 0.0

        print("PASS: Equal-material fork.")


        # Test 2: Intermediate check leads to material loss.
        board = chess.Board(
            "r5k1/8/1P2b3/1N6/8/4P3/4K3/8 w - - 0 1"
        )

        result = evaluate(
            board, "b5c7", ["c7"], ["a8", "e6"], engine
        )

        assert result.status == "UNPROFITABLE"
        assert result.is_acceptable is False
        assert result.net_material_gain < 0

        print("PASS: Unprofitable fork.")


        # Test 3: Genuine Lichess relative fork.
        with open(
            "data/benchmark/one_move_tactical_puzzles.jsonl",
            encoding="utf-8"
        ) as f:
            puzzles = [json.loads(line) for line in f]

        puzzle = next(
            p for p in puzzles
            if p["PuzzleId"] == "D0VOF"
        )

        board = chess.Board(puzzle["FEN"])
        board.push_uci(puzzle["OpponentMoveUCI"])

        move = puzzle["SolutionMoveUCI"]

        result = evaluate(
            board, move, ["h4"], ["g2", "f5"], engine
        )

        assert result.status == "PROFITABLE"
        assert result.is_acceptable is True
        assert result.net_material_gain > 0

        print("PASS: Profitable relative fork.")
        print("\nALL THREE REGRESSION TESTS PASSED.")

    finally:
        engine.quit()


if __name__ == "__main__":
    main()
