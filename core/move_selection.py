def select_move_for_explanation(
    classification,
    *,
    objective_signals=(),
):
    """Select mandatory classifications or explicitly verified teaching signals."""
    mandatory_reasons = {
        "Brilliant": "Move classified as Brilliant",
        "Inaccuracy": "Move classified as Inaccuracy",
        "Mistake": "Move classified as Mistake",
        "Blunder": "Move classified as Blunder",
    }
    selection_reasons = []
    selection_priority = 0

    mandatory_reason = mandatory_reasons.get(classification)
    if mandatory_reason:
        selection_reasons.append(mandatory_reason)
        selection_priority = 100

    for signal in objective_signals:
        if signal.get("verified") is not True:
            continue

        reason = signal.get("reason")
        priority = signal.get("priority")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Verified teaching signals require a reason")
        if not isinstance(priority, int) or isinstance(priority, bool):
            raise ValueError(
                "Verified teaching signals require an integer priority"
            )

        selection_reasons.append(reason)
        selection_priority = max(selection_priority, priority)

    return {
        "should_explain": bool(selection_reasons),
        "selection_reasons": selection_reasons,
        "selection_priority": selection_priority,
    }
