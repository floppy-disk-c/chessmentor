import chess

from core.engine import MIN_ANALYSIS_DEPTH
from core.engine import get_candidate_moves, get_principal_variations
from core.coach import select_coaching_move
from core.explainer import explain_move_with_source
from core.llm_explainer import is_llm_enabled
from core.move_features import evaluate_move_features


def generate_lesson(
    board,
    target_rating,
    depth=18,
    *,
    played_move=None,
    evaluation_before=None,
    evaluation_after=None,
    candidates=None,
    evaluation_after_best=None,
    classification=None,
    centipawn_loss=None,
    win_probability_loss=None,
    mate_loss=None,
    brilliant_evidence=None,
    principal_variations=None,
    selection_reasons=None,
    selection_priority=None,
    allow_llm=True,
    provider_explanation=None,
    provider_source=None,
):
    if depth < MIN_ANALYSIS_DEPTH:
        raise ValueError(f"Analysis depth must be at least {MIN_ANALYSIS_DEPTH}")

    # 1. Get Stockfish candidate moves
    if candidates is None:
        candidates = get_candidate_moves(
            board.fen(),
            depth=depth,
            multipv=2
        )

    # 2. Select a coaching recommendation
    recommendation = select_coaching_move(
        board,
        candidates,
        target_rating
    )

    features_cache = {}

    def features_for(move_san):
        if move_san is None:
            return None
        if move_san in features_cache:
            return features_cache[move_san]
        move = board.parse_san(move_san)
        features = evaluate_move_features(board.copy(), move)
        features.update({
            "from_square": chess.square_name(move.from_square),
            "to_square": chess.square_name(move.to_square),
            "is_castling": board.is_castling(move),
        })
        position_after = board.copy()
        position_after.push(move)
        features["position_after_fen"] = position_after.fen()
        features_cache[move_san] = features
        return features

    side_to_move = "White" if board.turn else "Black"
    opponent = "Black" if board.turn else "White"
    variation_moves = [
        move
        for move in (
            played_move,
            recommendation["recommended_move"],
        )
        if move is not None
    ]
    available_variations = principal_variations or {}
    if is_llm_enabled():
        engine_variations = get_principal_variations(
            board.fen(),
            variation_moves,
            depth=depth,
        )
        available_variations = {
            **engine_variations,
            **available_variations,
        }

    def variation_for(move_san):
        moves = available_variations.get(move_san)
        if not moves:
            return None
        return {"source": "Stockfish", "moves": moves}

    explanation_context = {
        "fen": board.fen(),
        "side_to_move": side_to_move,
        "evaluation_perspective": side_to_move,
        "evaluation_sign_meaning": {
            "positive_cp": f"advantage for {side_to_move}",
            "negative_cp": f"advantage for {opponent}",
            "positive_mate": f"forced mate against {opponent}",
            "negative_mate": f"forced mate against {side_to_move}",
        },
        "played_move": played_move,
        "recommended_move": recommendation["recommended_move"],
        "engine_best_move": recommendation["engine_best_move"],
        "recommended_is_engine_best": (
            recommendation["recommended_move"]
            == recommendation["engine_best_move"]
        ),
        "teaching_reasons": recommendation.get("teaching_reasons", []),
        "candidate_moves": candidates,
        "evaluation_before": evaluation_before,
        "evaluation_after": evaluation_after,
        "evaluation_after_best": evaluation_after_best,
        "classification": classification,
        "centipawn_loss": centipawn_loss,
        "win_probability_loss": win_probability_loss,
        "mate_loss": mate_loss,
        "brilliant_evidence": brilliant_evidence,
        "selection_reasons": selection_reasons or [],
        "selection_priority": selection_priority,
        "principal_variations": {
            "played_move": variation_for(played_move),
            "recommended_move": variation_for(
                recommendation["recommended_move"]
            ),
            "engine_best_move": variation_for(
                recommendation["engine_best_move"]
            ),
        },
        "move_features": {
            "played_move": features_for(played_move),
            "recommended_move": features_for(
                recommendation["recommended_move"]
            ),
            "engine_best_move": features_for(
                recommendation["engine_best_move"]
            ),
        },
        "candidate_move_features": {
            candidate["move"]: features_for(candidate["move"])
            for candidate in candidates[:3]
        },
        "target_rating": target_rating,
        "target_rating_semantics": (
            "The learner's target difficulty; not a position evaluation "
            "or a player identity."
        ),
    }

    # 3. Generate an explanation
    explanation, explanation_source = explain_move_with_source(
        board,
        recommendation["recommended_move"],
        recommendation["engine_best_move"],
        context=explanation_context,
        provider_explanation=provider_explanation,
        provider_source=provider_source,
        allow_llm=allow_llm,
    )

    # 4. Combine everything
    return {
        **recommendation,
        "explanation": explanation,
        "explanation_source": explanation_source,
        "candidates": candidates,
        "principal_variations": explanation_context["principal_variations"],
    }