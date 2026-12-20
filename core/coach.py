import chess

from core.evaluation import candidate_is_eligible, candidate_score_key


def assess_teaching_value(board, move):

    score = 0
    reasons = []

    moving_piece = board.piece_at(move.from_square)

    # Reward developing knights and bishops
    if moving_piece and moving_piece.piece_type in (
        chess.KNIGHT,
        chess.BISHOP
    ):

        if board.is_pseudo_legal(move):
            if board.piece_type_at(move.from_square) in (
                chess.KNIGHT,
                chess.BISHOP
            ):
                if board.fullmove_number <= 15:
                    score += 2
                    reasons.append("Develops a minor piece")

    # Reward castling
    if board.is_castling(move):
        score += 2
        reasons.append("Improves king safety")

    # Reward central pawn moves
    if moving_piece and moving_piece.piece_type == chess.PAWN:

        destination = chess.square_file(move.to_square)

        if destination in (3, 4):
            score += 1
            reasons.append("Influences the centre")

    return {
        "score": score,
        "reasons": reasons
    }


def select_coaching_move(board, candidates, target_rating):

    if not candidates:
        raise ValueError("No candidate moves provided")

    candidates = sorted(candidates, key=candidate_score_key, reverse=True)

    best_move = candidates[0]

    if target_rating < 800:
        max_loss = 0.50
    elif target_rating < 1000:
        max_loss = 0.35
    elif target_rating < 1200:
        max_loss = 0.25
    else:
        max_loss = 0.15

    suitable_moves = []

    for candidate in candidates:

        if candidate_is_eligible(best_move, candidate, max_loss):

            move = board.parse_san(candidate["move"])

            teaching = assess_teaching_value(board, move)

            suitable_moves.append({
                **candidate,
                "teaching_score": teaching["score"],
                "teaching_reasons": teaching["reasons"]
            })

    selected_move = max(
        suitable_moves,
        key=lambda x: (x["teaching_score"], candidate_score_key(x))
    )

    return {
        "engine_best_move": best_move["move"],
        "recommended_move": selected_move["move"],
        "engine_evaluation": best_move["evaluation"],
        "recommended_evaluation": selected_move["evaluation"],
        "engine_score": best_move.get("score"),
        "recommended_score": selected_move.get("score"),
        "target_rating": target_rating,
        "teaching_reasons": selected_move["teaching_reasons"]
    }