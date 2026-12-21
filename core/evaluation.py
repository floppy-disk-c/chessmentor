import math


def describe_score(score, perspective):
    score = score.pov(perspective)

    if score.is_mate():
        return {
            "type": "mate",
            "value": score.mate()
        }

    return {
        "type": "cp",
        "value": score.score()
    }


CLASSIFICATION_THRESHOLDS = {
    "excellent": 0.02,
    "good": 0.05,
    "inaccuracy": 0.10,
    "mistake": 0.20,
}


def win_probability(score):
    """Convert a mover-perspective engine score to its win probability."""
    if score["type"] == "mate":
        value = score["value"]
        if not isinstance(value, int):
            raise ValueError("Mate scores must have an integer value")
        return 1.0 if value > 0 else 0.0
    if score["type"] != "cp":
        raise ValueError(f"Unknown score type: {score['type']!r}")

    scaled_score = 0.00368208 * score["value"]
    if scaled_score >= 0:
        return 1 / (1 + math.exp(-scaled_score))
    exp_score = math.exp(scaled_score)
    return exp_score / (1 + exp_score)


def classify_probability_loss(loss):
    if loss is None:
        return None
    if loss <= CLASSIFICATION_THRESHOLDS["excellent"]:
        return "Excellent"
    if loss <= CLASSIFICATION_THRESHOLDS["good"]:
        return "Good"
    if loss <= CLASSIFICATION_THRESHOLDS["inaccuracy"]:
        return "Inaccuracy"
    if loss <= CLASSIFICATION_THRESHOLDS["mistake"]:
        return "Mistake"
    return "Blunder"


def compare_evaluations(before_score, after_score, perspective):
    score_before = describe_score(before_score, perspective)
    score_after = describe_score(after_score, perspective)
    before_probability = win_probability(score_before)
    after_probability = win_probability(score_after)
    probability_loss = max(0.0, before_probability - after_probability)
    centipawn_loss = None
    if score_before["type"] == "cp" and score_after["type"] == "cp":
        centipawn_loss = max(
            0,
            score_before["value"] - score_after["value"],
        )

    return {
        "score_before": score_before,
        "score_after": score_after,
        "centipawn_loss": centipawn_loss,
        "win_probability_loss": probability_loss,
        "classification": classify_probability_loss(probability_loss),
        "significant_mistake": probability_loss > 0.05,
    }


def classify_move_outcome(
    score_before,
    score_played,
    score_best,
    *,
    played_move,
    best_move,
    brilliant_evidence=None,
    second_best_score=None,
    is_only_legal_move=False,
    is_obvious_recapture=False,
    is_book=False,
):
    best_probability = win_probability(score_best)
    played_probability = win_probability(score_played)
    loss = max(0.0, best_probability - played_probability)
    played_matches_best = (
        played_move is not None
        and best_move is not None
        and played_move == best_move
    )

    if is_book:
        classification = "Book"
    elif (
        brilliant_evidence
        and brilliant_evidence.get("verified")
        and loss <= CLASSIFICATION_THRESHOLDS["excellent"]
        and played_probability >= 0.50
        and second_best_score is not None
        and win_probability(second_best_score) < 0.95
    ):
        classification = "Brilliant"
    elif (
        played_matches_best
        and second_best_score is not None
        and not is_only_legal_move
        and not is_obvious_recapture
        and (
            best_probability - win_probability(second_best_score)
            >= 0.15
        )
    ):
        classification = "Great"
    elif played_matches_best or loss == 0:
        classification = "Best"
    else:
        classification = classify_probability_loss(loss)

    mate_loss = None
    if score_played["type"] == "mate" or score_best["type"] == "mate":
        mate_loss = {
            "played": score_played["value"],
            "best": score_best["value"],
            "played_distance": (
                abs(score_played["value"])
                if score_played["type"] == "mate"
                else None
            ),
            "best_distance": (
                abs(score_best["value"])
                if score_best["type"] == "mate"
                else None
            ),
        }

    cp_loss = None
    if score_played["type"] == "cp" and score_best["type"] == "cp":
        cp_loss = max(0, score_best["value"] - score_played["value"])

    return {
        "classification": classification,
        "win_probability_loss": loss,
        "best_win_probability": best_probability,
        "played_win_probability": played_probability,
        "centipawn_loss": cp_loss,
        "mate_loss": mate_loss,
        "brilliant_evidence": brilliant_evidence,
    }


def candidate_score_key(candidate):
    score = candidate.get("score")

    if score is None:
        return (1, candidate["evaluation"])

    if score["type"] == "mate":
        mate_in = score["value"] or 0
        if mate_in > 0:
            return (2, -mate_in)
        return (0, -mate_in)

    return (1, candidate["evaluation"])


def candidate_is_eligible(best_move, candidate, max_loss):
    best_score = best_move.get("score")
    candidate_score = candidate.get("score")

    if best_score and best_score["type"] == "mate":
        if best_score["value"] is not None and best_score["value"] > 0:
            return (
                candidate_score is not None
                and candidate_score["type"] == "mate"
                and candidate_score["value"] is not None
                and candidate_score["value"] > 0
            )
        return candidate_score_key(candidate) >= candidate_score_key(best_move)

    if candidate_score and candidate_score["type"] == "mate":
        return (
            candidate_score["value"] is not None
            and candidate_score["value"] > 0
        )

    return best_move["evaluation"] - candidate["evaluation"] <= max_loss
