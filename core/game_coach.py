import chess
import chess.pgn
import chess.engine
import io

from core.engine import STOCKFISH_PATH
from core.lesson import generate_lesson


def coach_game(pgn_text, target_rating, player_color="White", depth=12):

    game = chess.pgn.read_game(io.StringIO(pgn_text))

    if game is None:
        raise ValueError("Could not read PGN")

    board = game.board()

    lessons = []

    player_turn = (
        chess.WHITE if player_color == "White"
        else chess.BLACK
    )

    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:

        for ply_index, move in enumerate(game.mainline_moves(), start=1):

            current_player = board.turn
            played_move = board.san(move)

            if current_player == player_turn:

                before = engine.analyse(
                    board,
                    chess.engine.Limit(depth=depth)
                )

                board.push(move)

                after = engine.analyse(
                    board,
                    chess.engine.Limit(depth=depth)
                )

                before_score = before["score"].pov(current_player).score(
                    mate_score=10000
                )

                after_score = after["score"].pov(current_player).score(
                    mate_score=10000
                )

                centipawn_loss = max(0, before_score - after_score)

                if centipawn_loss >= 50:

                    lesson = generate_lesson(
                        chess.Board(before["root"]) if False else board.copy(),
                        target_rating,
                        depth
                    )

                    lessons.append({
                        "ply_index": ply_index,
                        "played_move": played_move,
                        "centipawn_loss": centipawn_loss,
                        "recommended_move": lesson["recommended_move"],
                        "explanation": lesson["explanation"]
                    })

            else:
                board.push(move)

    return lessons