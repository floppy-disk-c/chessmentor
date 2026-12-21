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


def has_brilliant_criteria(
    board,
    move,
    *,
    win_probability_loss,
    played_win_probability,
    second_best_win_probability,
):
    if move not in board.legal_moves:
        raise ValueError("Illegal move")

    post_move = board.copy()
    moving_player = board.turn
    post_move.push(move)
    material_gain = evaluate_move_features(board, move)["material_change"]
    exposure_loss = _material_loss_from_exposed_piece(post_move, moving_player)
    material_loss = (
        exposure_loss - max(0, material_gain)
        if exposure_loss is not None
        else None
    )
    if material_loss is not None and material_loss <= 0:
        material_loss = None
    is_forced_check_evasion = (
        board.is_check() and board.legal_moves.count() == 1
    )
    verified = (
        material_loss is not None
        and win_probability_loss <= 0.02
        and played_win_probability >= 0.50
        and second_best_win_probability is not None
        and second_best_win_probability < 0.95
        and not is_forced_check_evasion
    )
    reasons = (
        ["verified net material loss after exchange"]
        if verified
        else []
    )

    return {
        "verified": verified,
        "reasons": reasons,
        "net_material_loss": material_loss,
        "forced_check_evasion": is_forced_check_evasion,
    }


def _material_loss_from_exposed_piece(board, moving_player):
    largest_loss = None
    for square, piece in board.piece_map().items():
        if piece.color != moving_player or piece.piece_type == chess.PAWN:
            continue
        if not board.is_attacked_by(not moving_player, square):
            continue
        material_loss = _best_exchange_gain(board, square)
        if material_loss > 0 and (
            largest_loss is None or material_loss > largest_loss
        ):
            largest_loss = material_loss
    return largest_loss


def _best_exchange_gain(board, target_square):
    victim = board.piece_at(target_square)
    if victim is None or victim.color == board.turn:
        return 0

    best_gain = 0
    for capture in list(board.legal_moves):
        if capture.to_square != target_square or not board.is_capture(capture):
            continue

        gain = PIECE_VALUES[victim.piece_type]
        if capture.promotion is not None:
            gain += (
                PIECE_VALUES[capture.promotion]
                - PIECE_VALUES[chess.PAWN]
            )

        board.push(capture)
        gain -= _best_exchange_gain(board, target_square)
        board.pop()
        best_gain = max(best_gain, gain)

    return best_gain