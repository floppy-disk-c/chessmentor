from core.engine import get_candidate_moves

def main():
    starting_position = (
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    )

    candidates = get_candidate_moves(
        starting_position,
        depth=12,
        multipv=3
    )

    print("Top candidate moves:")

    for index, candidate in enumerate(candidates, start=1):
        print(
            f"{index}. {candidate['move']} "
            f"| Evaluation: {candidate['evaluation']}"
        )


if __name__ == "__main__":
    main()