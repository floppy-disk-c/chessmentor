import chess
import chess.engine

STOCKFISH_PATH = "/usr/games/stockfish"


def analyse_position(fen, depth=12):

    board = chess.Board(fen)

    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:

        result = engine.analyse(
            board,
            chess.engine.Limit(depth=depth)
        )

    return {
        "best_move": board.san(result["pv"][0]),
        "evaluation": result["score"].white().score(mate_score=10000) / 100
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

        candidates.append({
            "move": board.san(move),
            "evaluation": (
                result["score"]
                .pov(board.turn)
                .score(mate_score=10000) / 100
            )
        })

    return candidates