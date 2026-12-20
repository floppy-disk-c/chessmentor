import chess
import chess.pgn
import chess.engine
import io

from core.engine import STOCKFISH_PATH
from core.evaluation import (
    classify_centipawn_loss,
    compare_evaluations,
    describe_score
)

def classify_move(centipawn_loss):
    return classify_centipawn_loss(centipawn_loss)

def analyse_game(pgn_text, depth=12):

    game = chess.pgn.read_game(io.StringIO(pgn_text))

    if game is None:
        raise ValueError("Could not read PGN")

    board = game.board()

    results = []

    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:

        for move_number, move in enumerate(game.mainline_moves(), start=1):

            player = board.turn
            san_move = board.san(move)

            before_results = engine.analyse(
                board,
                chess.engine.Limit(depth=depth),
                multipv=3
            )

            before = before_results[0]

            candidate_moves = []

            for candidate in before_results:

                candidate_move = candidate["pv"][0]
                candidate_score = describe_score(
                    candidate["score"],
                    player
                )

                candidate_moves.append({
                    "move": board.san(candidate_move),
                    "evaluation": (
                        candidate_score["value"] / 100
                        if candidate_score["type"] == "cp"
                        else None
                    ),
                    "score": candidate_score
                })

            board.push(move)

            after = engine.analyse(
                board,
                chess.engine.Limit(depth=depth)
            )

            evaluation = compare_evaluations(
                before["score"],
                after["score"],
                player
            )
            centipawn_loss = evaluation["centipawn_loss"]
            classification = evaluation["classification"]
            before_value = evaluation["score_before"]["value"]
            after_value = evaluation["score_after"]["value"]

            results.append({
    "move_number": move_number,
    "player": "White" if player == chess.WHITE else "Black",
    "move": san_move,
    "evaluation_before": (
        before_value / 100
        if evaluation["score_before"]["type"] == "cp"
        else None
    ),
    "evaluation_after": (
        after_value / 100
        if evaluation["score_after"]["type"] == "cp"
        else None
    ),
    "score_before": evaluation["score_before"],
    "score_after": evaluation["score_after"],
    "centipawn_loss": centipawn_loss,
    "classification": classification,
    "engine_best_move": candidate_moves[0]["move"],
    "candidate_moves": candidate_moves
})

    return results