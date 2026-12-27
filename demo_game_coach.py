from core.game_coach import coach_game

pgn = """
[Event "Test Game"]
[White "Player"]
[Black "Opponent"]
[Result "*"]

1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7 *
"""

lessons = coach_game(
    pgn,
    target_rating=457,
    player_color="White",
    depth=18
)

print("\n========== CHESSMENTOR MISTAKE ANALYSIS ==========")

if not lessons:
    print("No significant mistakes detected.")

for lesson in lessons:

    print("\n--------------------------------")

    print("Move:", lesson["move_number"])
    print("Your move:", lesson["played_move"])

    print("Classification:", lesson["classification"])

    print("Centipawn loss:", lesson["centipawn_loss"])

    print("Recommended:", lesson["recommended_move"])

    print("Stockfish best:", lesson["engine_best_move"])

    print("\nExplanation:")
    print(lesson["explanation"])

print("\n=================================================")