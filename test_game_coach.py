from core.game_coach import coach_game

pgn = """
[Event "Test Game"]
[White "Player"]
[Black "Opponent"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *
"""

lessons = coach_game(
    pgn,
    target_rating=457,
    depth=10
)

for lesson in lessons:

    print("\n-------------------------")

    print("Move:", lesson["ply_index"])
    print("Your move:", lesson["played_move"])
    print("Recommended:", lesson["recommended_move"])
    print("Stockfish:", lesson["engine_best_move"])

    print("Explanation:", lesson["explanation"])