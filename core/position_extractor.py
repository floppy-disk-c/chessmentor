import chess
import chess.pgn
import io


def extract_position(pgn_text, ply_index):

    game = chess.pgn.read_game(io.StringIO(pgn_text))

    if game is None:
        raise ValueError("Could not read PGN")

    board = game.board()

    moves = list(game.mainline_moves())

    if ply_index < 1 or ply_index > len(moves):
        raise ValueError("Invalid ply index")

    for move in moves[:ply_index - 1]:
        board.push(move)

    selected_move = moves[ply_index - 1]

    return {
        "board": board,
        "fen": board.fen(),
        "played_move": board.san(selected_move),
        "player": "White" if board.turn == chess.WHITE else "Black",
        "ply_index": ply_index,
        "full_move_number": board.fullmove_number
    }