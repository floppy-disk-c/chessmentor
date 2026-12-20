import chess
import chess.engine

from core.evaluation import describe_score

STOCKFISH_PATH = "/usr/games/stockfish"


def analyse_position(fen, depth=12):

    board = chess.Board(fen)

    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:

        result = engine.analyse(
            board,
            chess.engine.Limit(depth=depth)
        )

    score = describe_score(result["score"], chess.WHITE)

    return {
        "best_move": board.san(result["pv"][0]),
        "evaluation": score["value"] / 100 if score["type"] == "cp" else None,
        "score": score
    }
def get_candidate_moves(fen, depth=12, multipv=3):

    board = chess.Board(fen)

    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:

        results = engine.analyse(
            board,
            chess.engine.Limit(depth=depth),
            multipv=multipv
        )

    candidates = []

    for result in results:

        move = result["pv"][0]
        score = describe_score(result["score"], board.turn)

        candidates.append({
            "move": board.san(move),
            "evaluation": score["value"] / 100 if score["type"] == "cp" else None,
            "score": score
        })

    return candidates