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


def classify_centipawn_loss(centipawn_loss):
    if centipawn_loss < 50:
        return "Good"
    if centipawn_loss < 100:
        return "Inaccuracy"
    if centipawn_loss < 200:
        return "Mistake"
    return "Blunder"


def compare_evaluations(before_score, after_score, perspective):
    before = before_score.pov(perspective)
    after = after_score.pov(perspective)
    score_before = describe_score(before_score, perspective)
    score_after = describe_score(after_score, perspective)

    if not before.is_mate() and not after.is_mate():
        centipawn_loss = max(0, before.score() - after.score())
        classification = classify_centipawn_loss(centipawn_loss)
        significant_mistake = centipawn_loss >= 50
    else:
        centipawn_loss = None
        before_mate = before.mate()
        after_mate = after.mate()

        if after.is_mate() and after_mate is not None and after_mate > 0:
            classification = "Forced mate for player"
            significant_mistake = False
        elif before.is_mate() and before_mate is not None and before_mate > 0:
            classification = "Forced mate opportunity lost"
            significant_mistake = True
        else:
            classification = "Forced mate against player"
            significant_mistake = (
                after.is_mate()
                and (
                    not before.is_mate()
                    or (
                        before_mate is not None
                        and after_mate is not None
                        and after_mate > before_mate
                    )
                )
            )

    return {
        "score_before": score_before,
        "score_after": score_after,
        "centipawn_loss": centipawn_loss,
        "classification": classification,
        "significant_mistake": significant_mistake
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
