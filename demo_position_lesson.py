from core.position_extractor import extract_position
from core.lesson import generate_lesson

pgn = """
[Event "Test Game"]
[White "Player"]
[Black "Opponent"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 *
"""

position = extract_position(pgn, 3)

target_rating = 457

lesson = generate_lesson(
    position["board"],
    target_rating
)

print("\n========== CHESSMENTOR GAME LESSON ==========")

print("Player:", position["player"])
print("Move:", position["full_move_number"])
print("Your played move:", position["played_move"])

print("\nChessMentor recommends:", lesson["recommended_move"])
print("Stockfish's best move:", lesson["engine_best_move"])

print("\nExplanation:")
print(lesson["explanation"])

print("\n=============================================")