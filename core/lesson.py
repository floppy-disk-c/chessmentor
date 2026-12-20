from core.engine import get_candidate_moves
from core.coach import select_coaching_move
from core.explainer import explain_move


def generate_lesson(board, target_rating, depth=12):

    # 1. Get Stockfish candidate moves
    candidates = get_candidate_moves(
        board.fen(),
        depth=depth,
        multipv=3
    )

    # 2. Select a coaching recommendation
    recommendation = select_coaching_move(
        board,
        candidates,
        target_rating
    )

    # 3. Generate an explanation
    explanation = explain_move(
        board,
        recommendation["recommended_move"],
        recommendation["engine_best_move"]
    )

    # 4. Combine everything
    return {
        **recommendation,
        "explanation": explanation,
        "candidates": candidates
    }