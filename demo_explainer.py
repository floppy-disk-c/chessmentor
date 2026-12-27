import chess

from core.explainer import explain_move

def main():
    board = chess.Board()

    recommended_move = "Nf3"
    engine_best_move = "e4"

    explanation = explain_move(
        board,
        recommended_move,
        engine_best_move
    )

    print("\nCHESSMENTOR EXPLANATION")
    print("-----------------------")
    print(explanation)


if __name__ == "__main__":
    main()