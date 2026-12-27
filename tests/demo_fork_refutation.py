import chess
import chess.engine
from core.tactical_detection.fork_detector import detect_fork

def main():
    tests = [
        {
            "name": "Ra5: equal material is acceptable",
            "fen": "r3b1k1/8/8/1N6/8/8/8/4K3 w - - 0 1",
            "status": "EQUAL",
            "acceptable": True,
            "profitable": False,
        },
        {
            "name": "Bc4+: negative material gain is rejected",
            "fen": "r5k1/8/1P2b3/1N6/8/4P3/4K3/8 w - - 0 1",
            "status": "UNPROFITABLE",
            "acceptable": False,
            "profitable": False,
        },
    ]

    engine = chess.engine.SimpleEngine.popen_uci("/usr/games/stockfish")

    try:
        for test in tests:
            board = chess.Board(test["fen"])

            result = detect_fork(
                board,
                "b5c7",
                engine=engine,
                depth=18,
                min_gain_threshold=0.0,
                allow_pawn_targets=True,
            )

            assert result.is_fork
            assert result.outcome_status == test["status"]
            assert result.is_acceptable == test["acceptable"]
            assert result.is_profitable == test["profitable"]

            print("PASS:", test["name"])
            print("Status:", result.outcome_status)
            print("Material gain:", result.estimated_net_gain)

    finally:
        engine.quit()


if __name__ == "__main__":
    main()
