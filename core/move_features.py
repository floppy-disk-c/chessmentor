import chess

PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0
}


def calculate_material_balance(board):

    white_material = 0
    black_material = 0

    for piece_type, value in PIECE_VALUES.items():

        white_material += (
            len(board.pieces(piece_type, chess.WHITE)) * value
        )

        black_material += (
            len(board.pieces(piece_type, chess.BLACK)) * value
        )

    return white_material - black_material


def evaluate_move_features(board, move):

    if move not in board.legal_moves:
        raise ValueError("Illegal move")

    features = {}

    moving_piece = board.piece_at(move.from_square)

    captured_piece = board.piece_at(move.to_square)

    # Handle en passant captures
    if board.is_en_passant(move):
        captured_piece = chess.Piece(
            chess.PAWN,
            not board.turn
        )

    # Capture detection
    features["is_capture"] = board.is_capture(move)

    # Material calculation
    material_before = calculate_material_balance(board)

    moving_player = board.turn

    board.push(move)

    material_after = calculate_material_balance(board)

    material_change = material_after - material_before

    if moving_player == chess.BLACK:
        material_change = -material_change

    # Check detection
    features["gives_check"] = board.is_check()

    # Captured piece
    features["captured_piece"] = (
        captured_piece.symbol()
        if captured_piece else None
    )

    # Moving piece
    features["moving_piece"] = (
        moving_piece.symbol()
        if moving_piece else None
    )

    features["material_change"] = material_change

    # Restore original board
    board.pop()

    return features