import json
import chess
import chess.engine

from pathlib import Path
from core.tactical_detection.fork_detector import detect_fork

PUZZLE_ID = "mUfjw"
DEPTH = 14
MULTIPV = 5
MAX_EVAL_LOSS = 50  # 0.50 pawns

path = Path("data/benchmark/lichess_fork_1000.jsonl")

with path.open() as f:
    puzzles = [json.loads(line) for line in f]

puzzle = next(
    (p for p in puzzles if p["PuzzleId"] == PUZZLE_ID),
    None
)

if puzzle is None:
    raise SystemExit("Puzzle not found.")

engine = chess.engine.SimpleEngine.popen_uci("/usr/games/stockfish")

try:
    board = chess.Board(puzzle["FEN"])

    print("PUZZLE:", PUZZLE_ID)
    print("RATING:", puzzle["Rating"])
    print("THEMES:", puzzle["LichessThemes"])

    for ply, uci in enumerate(puzzle["MovesUCI"]):

        move = chess.Move.from_uci(uci)

        if ply == 0:
            board.push(move)
            continue

        if ply % 2 == 1:
            official_san = board.san(move)

            print("\n" + "=" * 50)
            print("SOLUTION MOVE:", (ply + 1) // 2)
            print("OFFICIAL MOVE:", official_san)

            infos = engine.analyse(
                board,
                chess.engine.Limit(depth=DEPTH),
                multipv=MULTIPV,
            )

            candidates = []

            for info in infos:
                if not info.get("pv"):
                    continue

                candidate = info["pv"][0]
                score = info["score"].pov(board.turn)
                centipawns = score.score(mate_score=100000)

                candidates.append({
                    "move": candidate,
                    "score": centipawns,
                    "san": board.san(candidate),
                })

            if not candidates:
                print("No candidates returned.")
                board.push(move)
                continue

            best_score = max(c["score"] for c in candidates)

            print("\nSTOCKFISH CANDIDATES:")

            for candidate in candidates:
                loss = best_score - candidate["score"]

                print(
                    candidate["san"],
                    "| Score:", candidate["score"] / 100,
                    "| Loss:", round(loss / 100, 2),
                )

                if loss <= MAX_EVAL_LOSS:
                    result = detect_fork(
                        board,
                        candidate["move"],
                        engine=engine,
                        depth=12,
                        allow_pawn_targets=True,
                    )

                    print(
                        "   FORK:", result.is_fork,
                        "| TYPE:", result.kind,
                        "| PROFITABLE:", result.is_profitable,
                    )

            official_found = any(
                c["move"] == move for c in candidates
            )

            print(
                "\nOFFICIAL MOVE IN TOP 5:",
                official_found
            )

        board.push(move)

finally:
    engine.quit()
