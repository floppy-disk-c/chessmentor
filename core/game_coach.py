import chess
import chess.pgn
import chess.engine
import io

from core.engine import STOCKFISH_PATH
from core.evaluation import (
    classify_centipawn_loss,
    compare_evaluations
)
from core.lesson import generate_lesson


def classify_move(centipawn_loss):
    return classify_centipawn_loss(centipawn_loss)


def coach_game(
    pgn_text,
    target_rating,
    player_color="White",
    depth=12
):

    game = chess.pgn.read_game(io.StringIO(pgn_text))

    if game is None:
        raise ValueError("Could not read PGN")

    board = game.board()

    player_turn = (
        chess.WHITE if player_color.lower() == "white"
        else chess.BLACK
    )

    lessons = []

    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:

        for ply_index, move in enumerate(
            game.mainline_moves(), start=1
        ):

            current_player = board.turn

            # Save the exact position before the move
            position_before = board.copy()

            played_move = board.san(move)

            if current_player == player_turn:

                # Analyse the position before the move
                before = engine.analyse(
                    position_before,
                    chess.engine.Limit(depth=depth)
                )

                # Play the actual move
                board.push(move)

                # Analyse the resulting position
                after = engine.analyse(
                    board,
                    chess.engine.Limit(depth=depth)
                )

                evaluation = compare_evaluations(
                    before["score"],
                    after["score"],
                    current_player
                )
                centipawn_loss = evaluation["centipawn_loss"]
                classification = evaluation["classification"]

                if evaluation["significant_mistake"]:

                    lesson = generate_lesson(
                        position_before,
                        target_rating,
                        depth,
                        played_move=played_move,
                        evaluation_before=evaluation["score_before"],
                        evaluation_after=evaluation["score_after"],
                    )

                    lessons.append({

                        "ply_index": ply_index,

                        "move_number": position_before.fullmove_number,

                        "player": player_color,

                        "played_move": played_move,

                        "centipawn_loss": centipawn_loss,

                        "classification": classification,

                        "score_before": evaluation["score_before"],

                        "score_after": evaluation["score_after"],

                        "recommended_move": lesson[
                            "recommended_move"
                        ],

                        "engine_best_move": lesson[
                            "engine_best_move"
                        ],

                        "explanation": lesson[
                            "explanation"
                        ],

                        "fen": position_before.fen()

                    })

            else:

                # Opponent's move
                board.push(move)

    return lessons