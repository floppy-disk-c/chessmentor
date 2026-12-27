import chess

from core.coach import select_coaching_move

def main():
    candidates = [
        {
            "move": "Nf3",
            "evaluation": 1.20
        },
        {
            "move": "Nc3",
            "evaluation": 1.10
        },
        {
            "move": "g3",
            "evaluation": 0.90
        }
    ]

    target_rating = 850

    result = select_coaching_move(
        chess.Board(),
        candidates,
        target_rating
    )

    assert result["engine_best_move"] == "Nf3"
    assert result["recommended_move"] in {"Nf3", "Nc3", "g3"}
    assert result["target_rating"] == target_rating

    print("Coaching results")

    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()