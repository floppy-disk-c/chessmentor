from core.engine import get_candidate_moves
from core.coach import select_coaching_move
from core.explainer import explain_move
from core.move_features import evaluate_move_features


def generate_lesson(
    board,
    target_rating,
    depth=12,
    *,
    played_move=None,
    evaluation_before=None,
    evaluation_after=None,
):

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

    def features_for(move_san):
        if move_san is None:
            return None
        move = board.parse_san(move_san)
        return evaluate_move_features(board.copy(), move)

    explanation_context = {
        "fen": board.fen(),
        "played_move": played_move,
        "recommended_move": recommendation["recommended_move"],
        "engine_best_move": recommendation["engine_best_move"],
        "teaching_reasons": recommendation.get("teaching_reasons", []),
        "candidate_moves": candidates,
        "evaluation_before": evaluation_before,
        "evaluation_after": evaluation_after,
        "move_features": {
            "played_move": features_for(played_move),
            "recommended_move": features_for(
                recommendation["recommended_move"]
            ),
            "engine_best_move": features_for(
                recommendation["engine_best_move"]
            ),
        },
        "target_rating": target_rating,
    }

    # 3. Generate an explanation
    explanation = explain_move(
        board,
        recommendation["recommended_move"],
        recommendation["engine_best_move"],
        context=explanation_context,
    )

    # 4. Combine everything
    return {
        **recommendation,
        "explanation": explanation,
        "candidates": candidates
    }