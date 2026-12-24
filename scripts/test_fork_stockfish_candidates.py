import json
import chess
import chess.engine

from pathlib import Path
from core.tactical_detection.fork_detector import detect_fork

INPUT = Path("data/benchmark/lichess_fork_1000.jsonl")
OUTPUT = Path("data/benchmark/fork_stockfish_candidates_report.json")

DEPTH = 14
MULTIPV = 5
MAX_EVAL_LOSS = 50  # 0.50 pawns
PROFITABILITY_DEPTH = 12

puzzles = [
    json.loads(line)
    for line in INPUT.open(encoding="utf-8")
]

engine = chess.engine.SimpleEngine.popen_uci("/usr/games/stockfish")

report = []
fork_events = []

total_positions = 0
official_move_strong = 0
positions_with_fork = 0

try:
    for number, puzzle in enumerate(puzzles, 1):

        board = chess.Board(puzzle["FEN"])
        moves = puzzle["MovesUCI"]

        puzzle_events = []
        puzzle_positions = []

        try:
            for ply, uci in enumerate(moves):

                official_move = chess.Move.from_uci(uci)

                if official_move not in board.legal_moves:
                    raise ValueError(f"Illegal move: {uci}")

                # Skip the opponent's initial move.
                is_solver_turn = ply >= 1 and ply % 2 == 1

                if is_solver_turn:
                    total_positions += 1

                    official_san = board.san(official_move)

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
                        cp = score.score(mate_score=100000)

                        candidates.append({
                            "move": candidate,
                            "san": board.san(candidate),
                            "score": cp,
                        })

                    if candidates:
                        best_score = max(c["score"] for c in candidates)

                        official_score = next(
                            (
                                c["score"] for c in candidates
                                if c["move"] == official_move
                            ),
                            None,
                        )

                        official_loss = (
                            best_score - official_score
                            if official_score is not None
                            else None
                        )

                        is_official_strong = (
                            official_loss is not None
                            and official_loss <= MAX_EVAL_LOSS
                        )

                        if is_official_strong:
                            official_move_strong += 1

                        strong_candidates = [
                            c for c in candidates
                            if best_score - c["score"] <= MAX_EVAL_LOSS
                        ]

                        position_forks = []

                        for candidate in strong_candidates:

                            result = detect_fork(
                                board,
                                candidate["move"],
                                engine=engine,
                                depth=PROFITABILITY_DEPTH,
                                min_gain_threshold=0.0,
                                allow_pawn_targets=True,
                            )

                            if result.is_fork:
                                event = {
                                    "PuzzleId": puzzle["PuzzleId"],
                                    "Rating": puzzle["Rating"],
                                    "solution_move_number": (ply + 1) // 2,
                                    "official_move": official_san,
                                    "official_move_is_candidate": (
                                        candidate["move"] == official_move
                                    ),
                                    "candidate_move": candidate["san"],
                                    "candidate_score": candidate["score"] / 100,
                                    "evaluation_loss": (
                                        best_score - candidate["score"]
                                    ) / 100,
                                    "fork": result.to_dict(),
                                }

                                position_forks.append(event)
                                puzzle_events.append(event)
                                fork_events.append(event)

                        puzzle_positions.append({
                            "solution_move_number": (ply + 1) // 2,
                            "official_move": official_san,
                            "official_move_in_top5": official_score is not None,
                            "official_move_loss": (
                                official_loss / 100
                                if official_loss is not None else None
                            ),
                            "official_move_is_strong": is_official_strong,
                            "strong_candidates": [
                                {
                                    "san": c["san"],
                                    "score": c["score"] / 100,
                                    "is_official": c["move"] == official_move,
                                }
                                for c in strong_candidates
                            ],
                            "forks": position_forks,
                        })

                        if position_forks:
                            positions_with_fork += 1

                board.push(official_move)

            error = None

        except Exception as exc:
            error = str(exc)

        report.append({
            "PuzzleId": puzzle["PuzzleId"],
            "Rating": puzzle["Rating"],
            "positions": puzzle_positions,
            "fork_events": puzzle_events,
            "error": error,
        })

        if number % 25 == 0:
            print(
                f"Processed {number}/{len(puzzles)} | "
                f"Positions: {total_positions} | "
                f"Fork events: {len(fork_events)}"
            )

finally:
    engine.quit()


# SUMMARY

absolute = [
    e for e in fork_events
    if e["fork"]["kind"] == "ABSOLUTE"
]

relative = [
    e for e in fork_events
    if e["fork"]["kind"] == "RELATIVE"
]

profitable = [
    e for e in fork_events
    if e["fork"]["is_profitable"] is True
]

unprofitable = [
    e for e in fork_events
    if e["fork"]["is_profitable"] is False
]

not_evaluated = [
    e for e in fork_events
    if e["fork"]["is_profitable"] is None
]

output = {
    "total_puzzles": len(puzzles),
    "total_solver_positions": total_positions,
    "official_moves_within_threshold": official_move_strong,
    "positions_with_strong_candidate_forks": positions_with_fork,
    "total_fork_events": len(fork_events),
    "absolute_forks": len(absolute),
    "relative_forks": len(relative),
    "profitable": len(profitable),
    "unprofitable": len(unprofitable),
    "not_evaluated": len(not_evaluated),
    "events": fork_events,
    "puzzles": report,
}

temp = OUTPUT.with_suffix(".tmp")
temp.write_text(json.dumps(output, indent=2), encoding="utf-8")
temp.replace(OUTPUT)

print("\n" + "=" * 50)
print("STOCKFISH-GUIDED FORK DETECTION")
print("=" * 50)
print("Puzzles:", len(puzzles))
print("Solver positions:", total_positions)
print("Official moves within 0.50 pawns:", official_move_strong)
print("Positions containing strong candidate forks:", positions_with_fork)
print("Fork events:", len(fork_events))
print("Absolute:", len(absolute))
print("Relative:", len(relative))
print("Profitable:", len(profitable))
print("Unprofitable:", len(unprofitable))
print("Not evaluated:", len(not_evaluated))
print("\nReport:", OUTPUT)
