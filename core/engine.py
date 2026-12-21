import logging

import chess
import chess.engine

from core.evaluation import describe_score

LOGGER = logging.getLogger(__name__)
STOCKFISH_PATH = "/usr/games/stockfish"
MIN_ANALYSIS_DEPTH = 18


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


def analyse_board(engine, board, depth=12, multipv=1):
    limit = chess.engine.Limit(depth=depth)
    if multipv and multipv > 1:
        return engine.analyse(
            board,
            limit,
            multipv=multipv,
        )
    return engine.analyse(board, limit)


def candidate_moves_from_results(board, results):
    candidates = []
    for result in results:
        pv = result.get("pv")
        if not pv:
            continue
        move = pv[0]
        score = describe_score(result["score"], board.turn)
        candidates.append({
            "move": board.san(move),
            "evaluation": (
                score["value"] / 100
                if score["type"] == "cp"
                else None
            ),
            "score": score,
        })
    return candidates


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


def get_principal_variations(fen, moves, depth=12):
    board = chess.Board(fen)
    roots = {
        move_san: board.parse_san(move_san)
        for move_san in dict.fromkeys(moves)
        if move_san is not None
    }
    if not roots:
        return {}

    try:
        with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:
            results = engine.analyse(
                board,
                chess.engine.Limit(depth=depth),
                multipv=len(roots) if len(roots) > 1 else None,
                root_moves=list(roots.values()),
            )
    except (chess.engine.EngineError, OSError) as error:
        LOGGER.warning(
            "Could not retrieve Stockfish principal variations (%s)",
            type(error).__name__,
        )
        return {}

    if not isinstance(results, list):
        results = [results]

    variations = {}
    for result in results:
        pv = result.get("pv")
        if not isinstance(pv, list) or not pv:
            continue

        root_san = board.san(pv[0])
        if roots.get(root_san) != pv[0]:
            continue

        line_board = board.copy()
        san_line = []
        for move in pv:
            if move not in line_board.legal_moves:
                san_line = []
                break
            san_line.append(line_board.san(move))
            line_board.push(move)

        if san_line:
            variations[root_san] = san_line

    return variations