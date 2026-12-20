import chess
import chess.pgn
import chess.engine
import io

from core.engine import STOCKFISH_PATH

def classify_move(centipawn_loss):

    if centipawn_loss < 50:
        return "Good"

    elif centipawn_loss < 100:
        return "Inaccuracy"

    elif centipawn_loss < 200:
        return "Mistake"

    else:
        return "Blunder"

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

                candidate_moves.append({
                    "move": board.san(candidate_move),
                    "evaluation": (
                        candidate["score"]
                        .pov(player)
                        .score(mate_score=10000) / 100
                    )
                })

            board.push(move)

            after = engine.analyse(
                board,
                chess.engine.Limit(depth=depth)
            )

            before_score = before["score"].pov(player).score(mate_score=10000)
            after_score = after["score"].pov(player).score(mate_score=10000)

            loss = before_score - after_score

            centipawn_loss = max(0, loss)

            classification = classify_move(centipawn_loss)

            results.append({
    "move_number": move_number,
    "player": "White" if player == chess.WHITE else "Black",
    "move": san_move,
    "evaluation_before": before_score / 100,
    "evaluation_after": after_score / 100,
    "centipawn_loss": centipawn_loss,
    "classification": classification,
    "engine_best_move": candidate_moves[0]["move"],
    "candidate_moves": candidate_moves
})

    return results